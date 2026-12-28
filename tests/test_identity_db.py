"""Key expiry, sign-in, data classes and the purge, against a real CockroachDB.

Needs TEST_DATABASE_URL, a disposable database, like the other database tests.
"""

from __future__ import annotations

import base64
import importlib
import json
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from test_orchestration_db import DIMENSION, URL, Team, ai, find

from app.agent import DecisionAgent
from app.db import ApproverRequired, Database, WorkspaceAuthenticationError
from app.orchestration.store import OrchestrationConflict
from app.signin import OidcProvider, SignIns, pkce_challenge
from scripts.migrate import apply_migrations
from scripts.purge_retention import purge, rules
from scripts.reset_approvers import reset

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run")

main_module = importlib.import_module("app.main")
ISSUER = "https://id.example.com"
REDIRECT = "https://testserver/api/auth/callback"


@pytest.fixture(scope="module")
def database():
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn, DIMENSION)
    db = Database(URL, DIMENSION, pool_max_size=8)
    yield db
    db.close()


def run_sql(sql: str, *values) -> list:
    with psycopg.connect(URL, autocommit=True) as conn:
        cursor = conn.execute(sql, values)
        return cursor.fetchall() if cursor.description else []


def say(database: Database, team: Team, message: str):
    agent = DecisionAgent(database=database, ai_service=ai, history_limit=10, memory_top_k=5)
    return agent.chat(workspace_id=team.workspace_id, workspace_token=team.token,
                      conversation_id=None, message=message)


# ---------- keys ----------


def test_an_expired_key_stops_working(database) -> None:
    team = Team(database)
    operator = team.member("operator")
    key = team.service.add_member(team.owner, "Sam", "operator")[1]
    team.who(key)

    run_sql("UPDATE workspace_members SET expires_at = now() WHERE workspace_id = %s",
            team.workspace_id)

    with pytest.raises(WorkspaceAuthenticationError):
        team.who(key)
    with pytest.raises(WorkspaceAuthenticationError):
        team.who(team.approver_key)
    assert operator.role == "operator"


def test_an_expired_approver_does_not_hand_approval_back_to_the_owner(database) -> None:
    team = Team(database)
    run_sql("UPDATE workspace_members SET expires_at = now() WHERE workspace_id = %s",
            team.workspace_id)

    with pytest.raises(OrchestrationConflict):
        team.service.add_member(team.owner, "Mallory", "approver")

    # Only the operator, with database access, can recover.
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        assert reset(conn, team.workspace_id, apply=False) == ["Priya"]
        assert reset(conn, team.workspace_id, apply=True) == ["Priya"]
    assert team.service.add_member(team.owner, "Priya", "approver")[1]


# ---------- approving memory changes ----------


def test_only_an_approver_changes_decisions_once_there_is_one(database) -> None:
    team = Team(database)
    say(database, team, "Decision: We will use OAuth for authentication.")
    proposal = say(database, team, "We are switching authentication to JWT.").memory_write
    operator_key = team.service.add_member(team.owner, "Sam", "operator")[1]

    for key in (team.token, operator_key):
        with pytest.raises(ApproverRequired):
            database.resolve_proposal(team.workspace_id, key, proposal.id, False)
    with pytest.raises(WorkspaceAuthenticationError):
        database.resolve_proposal(team.workspace_id, "x" * 43, proposal.id, False)
    database.resolve_proposal(team.workspace_id, team.approver_key, proposal.id, False)

    actor = run_sql("SELECT actor FROM audit_events WHERE workspace_id = %s "
                    "AND event = 'memory_rejected'", team.workspace_id)
    assert actor == [("approver:Priya",)]


# ---------- data classes ----------


def test_agents_are_not_shown_what_is_above_their_clearance(database) -> None:
    team = Team(database)
    decision = say(database, team,
                   "Decision: We will use OAuth for the login service.").memory_write

    def seen(clearance: str) -> list[UUID]:
        return [row["id"] for row in database.related_memories(
            team.workspace_id, ai.embed("login service"), 5, clearance=clearance)]

    def classify(data_class: str) -> None:
        database.classify_memory(team.workspace_id, team.approver_key, decision.id, data_class)

    assert decision.id in seen("internal")
    classify("confidential")
    assert decision.id not in seen("internal")
    assert decision.id in seen("confidential")
    classify("restricted")
    assert decision.id not in seen("confidential")


def test_a_run_hides_from_a_viewer_what_the_viewer_may_not_read(database) -> None:
    team = Team(database)
    decision = say(database, team,
                   "Decision: We will use OAuth for the login service.").memory_write
    database.classify_memory(team.workspace_id, team.approver_key, decision.id, "confidential")
    run = team.start("Fix the login service")
    viewer = team.member("viewer")

    def found(who) -> list[str]:
        tasks = team.service.get(who, run["id"])["tasks"]
        return [item["content"] for task in tasks if task["tool"] == "memory.search"
                for item in task["result"]["decisions"]]

    assert found(team.owner), "the research agent may read confidential decisions"
    assert found(viewer) == []


def test_a_replacement_keeps_the_higher_class(database) -> None:
    team = Team(database)
    old = say(database, team, "Decision: We will use OAuth for authentication.").memory_write
    database.classify_memory(team.workspace_id, team.approver_key, old.id, "restricted")

    new = say(database, team, "We are switching authentication to JWT.").memory_write

    assert run_sql("SELECT data_class FROM memories WHERE id = %s", new.id) == [("restricted",)]


def test_classifying_needs_the_same_key_as_approving(database, monkeypatch) -> None:
    team = Team(database)
    decision = say(database, team, "Decision: We will use OAuth for the API.").memory_write
    monkeypatch.setattr(main_module, "database", database)
    client = TestClient(main_module.app)
    body = {"workspace_id": str(team.workspace_id), "workspace_token": team.token,
            "memory_id": str(decision.id), "data_class": "public"}

    refused = client.post("/api/memories/classify", json=body)
    allowed = client.post("/api/memories/classify",
                          json={**body, "workspace_token": team.approver_key})
    nonsense = client.post("/api/memories/classify", json={**body, "data_class": "secret"})

    assert (refused.status_code, refused.json()["code"]) == (403, "approver_required")
    assert allowed.json()["data_class"] == "public"
    assert nonsense.status_code == 422


# ---------- sign-in ----------


class Provider:
    """A stand-in identity provider. It checks PKCE the way a real one does."""

    def __init__(self) -> None:
        self.codes: dict[str, dict] = {}

    def fetch(self, url: str, form: dict | None = None) -> dict:
        if url.endswith("/.well-known/openid-configuration"):
            return {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token"}
        grant = self.codes.pop(form["code"])
        assert pkce_challenge(form["code_verifier"]) == grant["challenge"]
        assert form["redirect_uri"] == REDIRECT
        claims = {"iss": ISSUER, "aud": "vault", "exp": time.time() + 300,
                  "nonce": grant["nonce"], "sub": grant["sub"], "email": grant["email"],
                  "email_verified": True}
        body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        return {"id_token": f"h.{body}.s"}

    def approve(self, location: str, email: str, sub: str) -> tuple[str, str]:
        """The person signs in at the provider. Returns (code, state)."""
        query = {name: values[0] for name, values in parse_qs(urlsplit(location).query).items()}
        assert query["code_challenge_method"] == "S256"
        code = f"code-{len(self.codes)}-{email}"
        self.codes[code] = {"challenge": query["code_challenge"], "nonce": query["nonce"],
                            "email": email, "sub": sub}
        return code, query["state"]


class Office:
    def __init__(self, database: Database, monkeypatch: pytest.MonkeyPatch) -> None:
        self.team = Team(database, sign_in_enabled=True)
        self.provider = Provider()
        sign_ins = SignIns(database, OidcProvider(
            issuer=ISSUER, client_id="vault", redirect_uri=REDIRECT, fetch=self.provider.fetch))
        monkeypatch.setattr(main_module.app.state, "sign_ins", sign_ins)
        monkeypatch.setattr(main_module.app.state, "orchestration", self.team.service)

    def browser(self) -> TestClient:
        return TestClient(main_module.app, base_url="https://testserver", follow_redirects=False)

    def invite(self, email: str, role: str = "approver") -> UUID:
        by = self.team.approver if role == "approver" else self.team.owner
        member_id, key = self.team.service.add_member(by, "Jane", role, email)
        assert key is None, "someone who signs in is never handed a key"
        return member_id

    def sign_in(self, email: str = "jane@example.com", sub: str = "account-1",
                client: TestClient | None = None) -> tuple[str, TestClient]:
        """Returns (the fragment the page lands on, the browser)."""
        client = client or self.browser()
        started = client.get(f"/api/auth/start?workspace={self.team.workspace_id}")
        code, state = self.provider.approve(started.headers["location"], email, sub)
        back = client.get("/api/auth/callback", params={"code": code, "state": state})
        return back.headers["location"].partition("#")[2], client

    def session(self, fragment: str, client: TestClient):
        return client.post("/api/auth/session", json={
            "workspace_id": str(self.team.workspace_id),
            "code": parse_qs(fragment)["signin"][0],
        })


@pytest.fixture
def office(database, monkeypatch) -> Office:
    return Office(database, monkeypatch)


def test_sign_in_gives_a_short_session_that_can_approve(office: Office) -> None:
    office.invite("Jane@Example.com")
    team = office.team
    run = team.start()
    task = find(run, "jira.create_issue")

    fragment, client = office.sign_in()
    session = office.session(fragment, client)
    again = office.session(fragment, client)
    decided = client.post("/api/orchestrations/decide", json={
        "workspace_id": str(team.workspace_id), "workspace_token": session.json()["key"],
        "run_id": str(run["id"]), "task_id": str(task["id"]), "approve": True,
        "action_hash": task["action_hash"],
    })

    assert session.status_code == 200
    assert session.json()["role"] == "approver"
    assert again.status_code == 403, "the one-time code works once"
    assert decided.status_code == 200
    actors = {event["actor"] for event in decided.json()["audit"]}
    assert "approver:Jane (signed in)" in actors
    hours = run_sql("SELECT extract(epoch FROM expires_at - created_at) / 3600 "
                    "FROM member_sessions WHERE workspace_id = %s", team.workspace_id)
    assert round(hours[0][0]) == 8


def test_signing_out_revoking_and_expiry_each_end_the_session(office: Office) -> None:
    member_id = office.invite("jane@example.com")
    team = office.team

    def signed_in() -> str:
        fragment, client = office.sign_in()
        return office.session(fragment, client).json()["key"]

    first = signed_in()
    office.browser().post("/api/auth/sign-out", json={
        "workspace_id": str(team.workspace_id), "workspace_token": first})
    with pytest.raises(WorkspaceAuthenticationError):
        team.who(first)

    second = signed_in()
    run_sql("UPDATE member_sessions SET expires_at = now() WHERE workspace_id = %s",
            team.workspace_id)
    with pytest.raises(WorkspaceAuthenticationError):
        team.who(second)

    third = signed_in()
    team.service.revoke_member(team.approver, member_id)
    with pytest.raises(WorkspaceAuthenticationError):
        team.who(third)


def test_only_invited_people_get_in(office: Office) -> None:
    office.invite("jane@example.com")

    stranger, _ = office.sign_in(email="eve@example.com", sub="account-9")
    office.sign_in()  # Jane's account is now the one tied to her address
    taken_over, _ = office.sign_in(sub="account-2")

    assert stranger == "signin_error=not_invited"
    assert taken_over == "signin_error=other_account"


def test_a_callback_works_only_in_the_browser_that_started_and_only_once(office: Office) -> None:
    office.invite("jane@example.com")
    victim, attacker = office.browser(), office.browser()
    started = attacker.get(f"/api/auth/start?workspace={office.team.workspace_id}")
    code, state = office.provider.approve(started.headers["location"], "jane@example.com",
                                          "account-1")
    link = {"code": code, "state": state}

    followed = victim.get("/api/auth/callback", params=link)
    finished = attacker.get("/api/auth/callback", params=link)
    attacker.cookies.set("dv_signin", state, domain="testserver.local", path="/api/auth")
    replayed = attacker.get("/api/auth/callback", params=link)

    assert followed.headers["location"] == "/#signin_error=expired"
    assert finished.headers["location"].startswith("/#signin=")
    assert replayed.headers["location"] == "/#signin_error=expired"


def test_the_cookie_is_locked_down(office: Office) -> None:
    started = office.browser().get(f"/api/auth/start?workspace={office.team.workspace_id}")
    cookie = started.headers["set-cookie"].lower()

    assert started.status_code == 303
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie


def test_sign_in_is_absent_until_configured(database, monkeypatch) -> None:
    team = Team(database)
    monkeypatch.setattr(main_module.app.state, "sign_ins", None)
    client = TestClient(main_module.app)

    assert client.get(f"/api/auth/start?workspace={team.workspace_id}").status_code == 404
    assert client.get("/api/config").json()["sign_in"] is False
    with pytest.raises(OrchestrationConflict):
        team.service.add_member(team.owner, "Jane", "viewer", "jane@example.com")


def test_only_managers_see_addresses(office: Office) -> None:
    office.invite("jane@example.com", role="viewer")
    viewer = office.team.member("viewer")

    def addresses(who) -> set:
        return {member["email"] for member in office.team.service.list_members(who)}

    assert "jane@example.com" in addresses(office.team.owner)
    assert addresses(viewer) == {None}


# ---------- retention ----------


def test_the_purge_counts_first_and_never_touches_decisions(database) -> None:
    team = Team(database)
    decision = say(database, team, "Decision: We will use OAuth for the API.").memory_write
    old = team.finish(team.start("Look up what we know about the API"))
    live = team.service.create(team.owner, "Look up what we know about the API")
    run_sql("UPDATE orchestration_runs SET updated_at = now() - INTERVAL '40 days' "
            "WHERE workspace_id = %s", team.workspace_id)
    run_sql("UPDATE conversations SET created_at = now() - INTERVAL '40 days' "
            "WHERE workspace_id = %s", team.workspace_id)
    run_sql("UPDATE messages SET created_at = now() - INTERVAL '40 days' WHERE conversation_id "
            "IN (SELECT id FROM conversations WHERE workspace_id = %s)", team.workspace_id)

    def count(table: str) -> int:
        return run_sql(f"SELECT count(*) FROM {table} WHERE workspace_id = %s",
                       team.workspace_id)[0][0]

    chosen = rules(runs_days=30, audit_days=None, chat_days=30, revoked_days=None)
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        planned = purge(conn, chosen, apply=False)
        assert count("orchestration_runs") == 2
        removed = purge(conn, chosen, apply=True)

    assert planned["finished runs"] >= 1 and removed["finished runs"] >= 1
    assert removed["old conversations"] >= 1
    remaining = [row[0] for row in run_sql(
        "SELECT id FROM orchestration_runs WHERE workspace_id = %s", team.workspace_id)]
    assert remaining == [live["id"]], "an unfinished run stays"
    assert old["id"] not in remaining
    assert count("conversations") == 0
    assert run_sql("SELECT count(*) FROM memories WHERE id = %s", decision.id) == [(1,)]
    assert run_sql("SELECT count(*) FROM audit_events WHERE workspace_id = %s "
                   "AND event = 'retention_purge'", team.workspace_id) == [(1,)]


def test_the_purge_forgets_revoked_addresses_and_old_history(office: Office) -> None:
    team = office.team
    member_id = office.invite("jane@example.com", role="viewer")
    team.service.revoke_member(team.owner, member_id)
    run_sql("UPDATE workspace_members SET revoked_at = now() - INTERVAL '40 days' WHERE id = %s",
            member_id)
    run_sql("UPDATE audit_events SET created_at = now() - INTERVAL '40 days' "
            "WHERE workspace_id = %s", team.workspace_id)

    chosen = rules(runs_days=None, audit_days=30, chat_days=None, revoked_days=30)
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        removed = purge(conn, chosen, apply=True)

    assert removed["emails of revoked members"] >= 1
    assert run_sql("SELECT email FROM workspace_members WHERE id = %s", member_id) == [(None,)]
    events = run_sql("SELECT event FROM audit_events WHERE workspace_id = %s", team.workspace_id)
    assert events == [("retention_purge",)]
