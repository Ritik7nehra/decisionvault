"""Orchestration against a real CockroachDB: approval, repeats, failures and who may do what.

Like test_db_integration.py, this needs TEST_DATABASE_URL to point at a disposable database.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.ai import DeterministicAIService
from app.db import (
    ApproverRequired,
    Database,
    RateLimitError,
    WorkspaceAuthenticationError,
)
from app.main import app
from app.orchestration.catalog import DEFAULT_SCOPES, TOOLS, Policy
from app.orchestration.connectors import SandboxConnectors, ToolCall
from app.orchestration.planner import RulePlanner
from app.orchestration.service import (
    OrchestrationService,
    PermissionDenied,
    Principal,
    idempotency_key,
)
from app.orchestration.store import OrchestrationConflict, RunNotFound, Store
from scripts.migrate import apply_migrations

URL = os.getenv("TEST_DATABASE_URL", "")
DIMENSION = 256
GOAL = "Fix the login bug and tell the team"
ai = DeterministicAIService(DIMENSION)

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run")


@pytest.fixture(scope="module")
def database():
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("SET CLUSTER SETTING feature.vector_index.enabled = true")
        apply_migrations(conn, DIMENSION)
    db = Database(URL, DIMENSION, pool_max_size=8)
    yield db
    db.close()


class Recorder:
    """The sandbox connectors, noting every call and failing on request."""

    def __init__(self, database: Database, fail: dict[str, int] | None = None) -> None:
        self.calls: list[str] = []
        self.fail = fail or {}
        self.inner = SandboxConnectors(
            lambda workspace_id, query, clearance: database.related_memories(
                workspace_id, ai.embed(query), 5, text=query, clearance=clearance
            )
        )

    def __getattr__(self, name: str):
        return getattr(self.inner, name)

    def execute(self, call: ToolCall):
        self.calls.append(call.tool)
        if self.fail.get(call.tool, 0):
            self.fail[call.tool] -= 1
            raise TimeoutError("the provider did not answer")
        return self.inner.execute(call)

    def effects(self) -> list[str]:
        """The calls that change something outside DecisionVault."""
        return [tool for tool in self.calls if TOOLS[tool].needs_approval]


class Team:
    """One workspace with a service around it and a key for each role."""

    def __init__(self, database: Database, **options) -> None:
        self.connectors = Recorder(database, options.pop("fail", None))
        scopes = options.pop("scopes", DEFAULT_SCOPES)
        self.service = OrchestrationService(
            store=Store(database),
            planner=RulePlanner(),
            connectors=self.connectors,
            ai_service=ai,
            policy=Policy(frozenset(scopes.split(",")), frozenset({"example.com"})),
            **({"limit_per_workspace_hourly": 1000, "limit_daily": 1_000_000} | options),
        )
        created = database.create_workspace("orchestration test")
        self.workspace_id: UUID = created["id"]
        self.token: str = created["workspace_token"]
        self.owner = self.who(self.token)
        self.approver_key = self.service.add_member(self.owner, "Priya", "approver")[1]
        self.approver = self.who(self.approver_key)

    def who(self, key: str) -> Principal:
        return self.service.principal(self.workspace_id, key)

    def member(self, role: str) -> Principal:
        by = self.approver if role == "approver" else self.owner
        return self.who(self.service.add_member(by, f"a {role}", role)[1])

    def start(self, goal: str = GOAL) -> dict:
        run = self.service.create(self.owner, goal)
        return self.service.advance(self.owner, run["id"])

    def get(self, run: dict) -> dict:
        return self.service.get(self.owner, run["id"])

    def decide(self, run: dict, tool: str, approve: bool = True) -> dict:
        task = find(run, tool)
        return self.service.decide(
            self.approver, run["id"], task["id"], approve=approve,
            action_hash=task["action_hash"],
        )

    def finish(self, run: dict) -> dict:
        """Approve everything and report handoffs until nothing is waiting."""
        for _ in range(10):
            run = self.get(run)
            waiting = [t for t in run["tasks"] if t["status"] == "awaiting_approval"]
            handed = [t for t in run["tasks"] if t["status"] == "handed_off"]
            if waiting:
                self.decide(run, waiting[0]["tool"])
            elif handed:
                self.service.report(self.owner, run["id"], handed[0]["id"], succeeded=True,
                                    summary="Done on a branch.")
            else:
                break
        return run


def find(run: dict, tool: str) -> dict:
    return [t for t in run["tasks"] if t["tool"] == tool and t["status"] != "cancelled"][-1]


def statuses(run: dict) -> dict[str, str]:
    return {t["tool"]: t["status"] for t in run["tasks"] if t["status"] != "cancelled"}


def test_planning_runs_nothing_and_starting_stops_at_the_first_approval(database) -> None:
    team = Team(database)

    planned = team.service.create(team.owner, GOAL)
    assert planned["status"] == "planned" and team.connectors.calls == []

    run = team.service.advance(team.owner, planned["id"])

    assert run["status"] == "waiting"
    assert statuses(run)["jira.create_issue"] == "awaiting_approval"
    assert team.connectors.calls == ["memory.search"]


def test_only_an_approver_can_approve(database) -> None:
    team = Team(database)
    run = team.start()
    task = find(run, "jira.create_issue")

    for who in (team.owner, team.member("operator"), team.member("viewer")):
        with pytest.raises(PermissionDenied):
            team.service.decide(who, run["id"], task["id"], approve=True,
                                action_hash=task["action_hash"])
    assert team.connectors.effects() == []


def test_the_workspace_token_cannot_make_a_second_approver(database) -> None:
    team = Team(database)

    with pytest.raises(OrchestrationConflict, match="already has an approver"):
        team.service.add_member(team.owner, "me too", "approver")
    with pytest.raises(PermissionDenied):
        team.service.add_member(team.member("operator"), "me too", "approver")
    with pytest.raises(PermissionDenied):
        team.service.create(team.approver, GOAL)  # an approver cannot also ask


def test_a_revoked_key_stops_working(database) -> None:
    team = Team(database)
    member_id, key = team.service.add_member(team.owner, "temp", "operator")

    team.service.revoke_member(team.owner, member_id)

    with pytest.raises(WorkspaceAuthenticationError):
        team.who(key)


def test_an_approval_is_for_the_action_that_was_read(database) -> None:
    team = Team(database)
    run = team.start()
    task = find(run, "jira.create_issue")

    with pytest.raises(OrchestrationConflict, match="changed"):
        team.service.decide(team.approver, run["id"], task["id"], approve=True,
                            action_hash="0" * 64)
    team.decide(run, "jira.create_issue")
    with pytest.raises(OrchestrationConflict, match="not waiting"):
        team.decide(run, "jira.create_issue")

    assert team.connectors.effects() == ["jira.create_issue"]


def test_a_whole_run_completes_and_leaves_a_record(database) -> None:
    team = Team(database)

    run = team.finish(team.start())

    assert run["status"] == "completed", statuses(run)
    assert team.connectors.effects() == [
        "jira.create_issue", "agent.handoff", "teams.post_message"
    ]
    events = [(event["event"], event["actor"]) for event in run["audit"]]
    assert ("run_created", "owner") in events
    assert ("approval_granted", "approver:Priya") in events
    assert ("tool_call_succeeded", "agent:operations") in events
    assert ("handoff_reported", "owner") in events
    assert ("run_completed", "system") in events


def test_rejecting_stops_that_action_and_what_depended_on_it(database) -> None:
    team = Team(database)

    run = team.decide(team.start(), "jira.create_issue", approve=False)

    assert run["status"] == "partial"
    assert statuses(run)["jira.create_issue"] == "rejected"
    assert statuses(run)["teams.post_message"] == "skipped"
    assert team.connectors.effects() == []


def test_starting_again_and_again_never_repeats_an_action(database) -> None:
    team = Team(database)
    run = team.start()
    team.decide(run, "jira.create_issue")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: team.service.advance(team.owner, run["id"]), range(4)))

    assert team.connectors.calls.count("memory.search") == 1
    assert team.connectors.calls.count("jira.create_issue") == 1


def test_a_paused_run_waits_even_when_approved(database) -> None:
    team = Team(database)
    run = team.start()
    team.service.control(team.owner, run["id"], "pause")

    run = team.decide(run, "jira.create_issue")

    assert run["status"] == "paused" and team.connectors.effects() == []
    with pytest.raises(OrchestrationConflict):
        team.service.advance(team.owner, run["id"])

    run = team.service.control(team.owner, run["id"], "resume")
    assert statuses(run)["jira.create_issue"] == "succeeded"


def test_a_cancelled_run_does_nothing_more(database) -> None:
    team = Team(database)
    run = team.start()

    run = team.service.control(team.owner, run["id"], "cancel")

    assert run["status"] == "cancelled"
    assert set(statuses({"tasks": run["tasks"]}).values()) <= {"succeeded"}
    with pytest.raises(OrchestrationConflict):
        team.service.advance(team.owner, run["id"])


def test_a_retry_after_a_failure_needs_a_new_approval(database) -> None:
    team = Team(database, fail={"jira.create_issue": 1})
    run = team.decide(team.start(), "jira.create_issue")
    assert run["status"] == "failed"
    assert find(run, "jira.create_issue")["error"] == "TimeoutError"

    run = team.service.retry(team.owner, run["id"], find(run, "jira.create_issue")["id"])
    assert statuses(run)["jira.create_issue"] == "awaiting_approval"
    assert team.connectors.calls.count("jira.create_issue") == 1

    run = team.decide(run, "jira.create_issue")
    assert statuses(run)["jira.create_issue"] == "succeeded"
    assert team.connectors.calls.count("jira.create_issue") == 2


def test_a_write_that_was_interrupted_is_not_repeated_by_itself(database) -> None:
    team = Team(database)
    run = team.start()
    team.service.control(team.owner, run["id"], "pause")
    run = team.decide(run, "jira.create_issue")
    # Take the task as the service would, then "crash" before the outcome is recorded.
    store = team.service.store
    store.move_run(team.workspace_id, run["id"], "system", allowed=("paused",), new="running",
                   event="run_resumed")
    task = find(team.get(run), "jira.create_issue")
    key = idempotency_key(run["id"], task["tool"], task["arguments"])
    assert store.claim(team.workspace_id, task, key) == "claimed"

    team.service.stale_task_seconds = 0
    run = team.service.advance(team.owner, run["id"])

    assert find(run, "jira.create_issue")["error"] == "outcome_unknown"
    assert team.connectors.effects() == []
    with pytest.raises(OrchestrationConflict, match="approver"):
        team.service.retry(team.owner, run["id"], task["id"])
    run = team.service.retry(team.approver, run["id"], task["id"])
    assert statuses(run)["jira.create_issue"] == "awaiting_approval"


def test_a_revised_plan_keeps_finished_work_and_asks_again(database) -> None:
    team = Team(database)
    run = team.decide(team.start(), "jira.create_issue")
    old_handoff = find(run, "agent.handoff")

    revised = team.service.revise(team.owner, run["id"], GOAL + " and write docs")

    assert revised["plan_version"] == 2 and revised["status"] == "planned"
    with pytest.raises(OrchestrationConflict):
        team.service.decide(team.approver, run["id"], old_handoff["id"], approve=True,
                            action_hash=old_handoff["action_hash"])
    done = team.finish(team.service.advance(team.owner, run["id"]))
    assert done["status"] == "completed", statuses(done)
    # The goal changed, so the new issue is a different action and was approved on its own.
    assert team.connectors.calls.count("jira.create_issue") == 2


def test_an_identical_revision_reuses_what_already_happened(database) -> None:
    team = Team(database)
    run = team.decide(team.start(), "jira.create_issue")
    team.service.revise(team.owner, run["id"], GOAL)

    run = team.service.advance(team.owner, run["id"])

    assert statuses(run)["jira.create_issue"] == "succeeded"
    assert team.connectors.calls.count("jira.create_issue") == 1


def test_the_same_request_key_gives_the_same_run(database) -> None:
    team = Team(database)

    first = team.service.create(team.owner, GOAL, request_key="request-0001")
    second = team.service.create(team.owner, GOAL, request_key="request-0001")

    assert first["id"] == second["id"] and len(team.service.runs(team.owner)) == 1
    with pytest.raises(OrchestrationConflict):
        team.service.create(team.owner, "Something else", request_key="request-0001")


def test_missing_scopes_and_outside_recipients_are_blocked(database) -> None:
    team = Team(database)

    run = team.start("Buy a licence for $500 from Acme and email boss@elsewhere.org about it")

    assert statuses(run)["erp.create_purchase_order"] == "blocked"
    assert statuses(run)["email.send"] in ("blocked", "skipped")
    assert team.connectors.effects() == []
    assert "policy_denied" in [event["event"] for event in run["audit"]]


def test_secrets_in_a_goal_are_not_stored(database) -> None:
    team = Team(database)
    secret = "password: " + "hunter2-not-real"

    run = team.start(f"Fix the login bug, the {secret}")

    with psycopg.connect(URL) as conn:
        stored = conn.execute(
            """
            SELECT string_agg(x, ' ') FROM (
                SELECT goal AS x FROM orchestration_runs WHERE id = %(run)s
                UNION ALL
                SELECT arguments::STRING FROM orchestration_tasks WHERE run_id = %(run)s
                UNION ALL
                SELECT details::STRING FROM audit_events WHERE run_id = %(run)s
            )
            """,
            {"run": run["id"]},
        ).fetchone()[0]
    assert "hunter2" not in stored and "redacted" in stored


def test_plans_are_limited(database) -> None:
    team = Team(database, limit_per_workspace_hourly=2)
    team.service.create(team.owner, GOAL)
    team.service.create(team.owner, GOAL)

    with pytest.raises(RateLimitError):
        team.service.create(team.owner, GOAL)


def test_one_workspace_cannot_read_another(database) -> None:
    mine, theirs = Team(database), Team(database)
    run = mine.service.create(mine.owner, GOAL)

    with pytest.raises(RunNotFound):
        theirs.service.get(theirs.owner, run["id"])
    with pytest.raises(WorkspaceAuthenticationError):
        theirs.service.principal(mine.workspace_id, theirs.token)


def test_memory_changes_are_on_the_audit_trail(database) -> None:
    from app.agent import DecisionAgent

    team = Team(database)
    agent = DecisionAgent(database=database, ai_service=ai, history_limit=10, memory_top_k=5)
    say = {"workspace_id": team.workspace_id, "workspace_token": team.token,
           "conversation_id": None}
    agent.chat(**say, message="Decision: We will use OAuth for authentication.")
    changed = agent.chat(**say, message="We are switching authentication to JWT.")
    # The team has an approver, so the workspace key can no longer approve.
    with pytest.raises(ApproverRequired):
        database.resolve_proposal(team.workspace_id, team.token, changed.memory_write.id, True)
    database.resolve_proposal(
        team.workspace_id, team.approver_key, changed.memory_write.id, True
    )

    run = team.service.create(team.owner, "Replace our authentication with JWT")

    with psycopg.connect(URL) as conn:
        events = [row[0] for row in conn.execute(
            "SELECT event FROM audit_events WHERE workspace_id = %s ORDER BY created_at",
            (team.workspace_id,),
        ).fetchall()]
    assert {"memory_stored", "memory_proposed", "memory_approved"} <= set(events)
    assert run["conflicts"], "a goal against an approved decision should say so"


def test_the_api_enforces_the_same_rules(database, monkeypatch: pytest.MonkeyPatch) -> None:
    team = Team(database)
    monkeypatch.setattr(app.state, "orchestration", team.service)
    client = TestClient(app)
    mine = {"workspace_id": str(team.workspace_id), "workspace_token": team.token}

    created = client.post("/api/orchestrations", json={**mine, "goal": GOAL})
    run = client.post("/api/orchestrations/advance",
                      json={**mine, "run_id": created.json()["id"]}).json()
    task = find(run, "jira.create_issue")
    body = {**mine, "run_id": run["id"], "task_id": task["id"], "approve": True,
            "action_hash": task["action_hash"]}
    refused = client.post("/api/orchestrations/decide", json=body)
    allowed = client.post("/api/orchestrations/decide",
                          json={**body, "workspace_token": team.approver_key})
    wrong = client.post("/api/orchestrations/get",
                        json={**mine, "workspace_token": "x" * 43, "run_id": run["id"]})

    assert created.status_code == 201
    assert (refused.status_code, refused.json()["code"]) == (403, "permission")
    assert allowed.status_code == 200
    assert wrong.status_code == 403
    assert team.token not in allowed.text and team.approver_key not in allowed.text
    assert client.get("/api/orchestrations/catalog").json()["roles"]
