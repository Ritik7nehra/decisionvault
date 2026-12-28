"""Jira inside a run: who reaches it, approval, and interrupted writes. Needs TEST_DATABASE_URL."""

from __future__ import annotations

import psycopg
import pytest
from fake_jira import EMAIL, TOKEN, FakeJira
from test_orchestration_db import DIMENSION, URL, Team, find, statuses

from app.db import Database
from app.orchestration.jira import Jira
from app.orchestration.store import OrchestrationConflict
from scripts.migrate import apply_migrations

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run")
CREATE = "jira.create_issue"


@pytest.fixture(scope="module")
def database():
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn, DIMENSION)
    db = Database(URL, DIMENSION, pool_max_size=8)
    yield db
    db.close()


@pytest.fixture
def fake():
    with FakeJira() as server:
        yield server


def connected(database: Database, fake: FakeJira, **options) -> Team:
    """A team whose workspace is the one Jira is connected to."""
    team = Team(database, **options)
    team.connectors.inner.jira = Jira(
        base_url=fake.base_url, email=EMAIL, token=lambda: TOKEN, project="KAN",
        workspace_id=team.workspace_id,
    )
    return team


def events(run: dict) -> list[str]:
    return [item["event"] for item in run["audit"]]


def test_an_issue_waits_for_approval_and_is_marked_real(database, fake) -> None:
    team = connected(database, fake)

    run = team.start()
    assert statuses(run)[CREATE] == "awaiting_approval" and fake.issues == []
    assert find(run, CREATE)["simulated"] is False
    assert find(run, CREATE)["arguments"]["project"] == "KAN"

    run = team.decide(run, CREATE)

    assert [issue["key"] for issue in fake.issues] == ["KAN-1"]
    assert find(run, CREATE)["result"]["key"] == "KAN-1"
    assert find(run, CREATE)["result"]["simulated"] is False


def test_another_workspace_stays_simulated(database, fake) -> None:
    team = connected(database, fake)
    other = Team(database)
    other.connectors.inner.jira = team.connectors.inner.jira

    run = other.decide(other.start(), CREATE)

    assert fake.requests == []
    assert find(run, CREATE)["simulated"] is True
    assert find(run, CREATE)["result"]["key"].startswith("ENG-")


def test_only_the_configured_project_may_be_written_to(database, fake) -> None:
    team = connected(database, fake)
    rules = team.service.planner

    class Elsewhere:
        name = "stand-in"

        def plan(self, goal, decisions, project="ENG"):
            return rules.plan(goal, decisions, project="OTHER")

    team.service.planner = Elsewhere()

    run = team.start()

    assert statuses(run)[CREATE] == "blocked" and fake.requests == []
    assert "only the Jira project KAN" in find(run, CREATE)["error"]


def test_a_lost_answer_is_looked_up_and_never_sent_twice(database, fake) -> None:
    team = connected(database, fake)
    fake.create_mode = "lose_answer"

    run = team.decide(team.start(), CREATE)
    assert find(run, CREATE)["error"] == "outcome_unknown" and run["status"] == "failed"

    run = team.service.advance(team.owner, run["id"])  # the page's Continue button

    assert statuses(run)[CREATE] == "succeeded" and len(fake.issues) == 1
    assert find(run, CREATE)["result"]["key"] == "KAN-1"
    assert "tool_call_recovered" in events(run)
    assert statuses(run)["agent.handoff"] == "awaiting_approval"  # what waited for it moves on


def test_retry_finds_the_issue_and_asks_for_no_new_approval(database, fake) -> None:
    team = connected(database, fake)
    fake.create_mode = "lose_answer"
    run = team.decide(team.start(), CREATE)

    run = team.service.retry(team.owner, run["id"], find(run, CREATE)["id"])

    assert statuses(run)[CREATE] == "succeeded" and len(fake.issues) == 1


def test_a_crash_before_the_result_is_saved_is_recovered_by_the_worker(
    database, fake, monkeypatch
) -> None:
    team = connected(database, fake, stale_task_seconds=0)
    run = team.start()
    finish = team.service.store.finish

    def crash(*args, **kwargs):
        raise KeyboardInterrupt  # the process stops between Jira answering and the record

    monkeypatch.setattr(team.service.store, "finish", crash)
    with pytest.raises(KeyboardInterrupt):
        team.decide(run, CREATE)
    monkeypatch.setattr(team.service.store, "finish", finish)
    assert statuses(team.get(run))[CREATE] == "running" and len(fake.issues) == 1

    assert team.service.recover_all() >= 1

    run = team.get(run)
    assert statuses(run)[CREATE] == "succeeded" and len(fake.issues) == 1
    assert statuses(run)["agent.handoff"] == "awaiting_approval"


def test_while_search_lags_only_an_approver_may_try_again(database, fake) -> None:
    team = connected(database, fake)
    fake.create_mode, fake.search_lags = "lose_answer", True
    run = team.decide(team.start(), CREATE)
    task_id = find(run, CREATE)["id"]

    with pytest.raises(OrchestrationConflict, match="approver"):
        team.service.retry(team.owner, run["id"], task_id)

    fake.create_mode, fake.search_lags = None, False  # Jira has caught up
    run = team.service.retry(team.approver, run["id"], task_id)
    assert statuses(run)[CREATE] == "succeeded" and len(fake.issues) == 1


def test_a_refusal_can_be_tried_again_after_a_new_approval(database, fake) -> None:
    team = connected(database, fake)
    fake.create_mode = "refuse"
    run = team.decide(team.start(), CREATE)
    assert find(run, CREATE)["error"] == "JiraRefused" and fake.issues == []

    fake.create_mode = None
    run = team.service.retry(team.owner, run["id"], find(run, CREATE)["id"])
    assert statuses(run)[CREATE] == "awaiting_approval"
    run = team.decide(run, CREATE)

    assert statuses(run)[CREATE] == "succeeded" and len(fake.issues) == 1
