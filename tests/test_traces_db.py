"""Export to comparison on real runs. Needs TEST_DATABASE_URL."""

from __future__ import annotations

import json

import psycopg
import pytest
from psycopg.rows import dict_row
from test_orchestration_db import DIMENSION, URL, Team, find

from app.db import Database
from app.orchestration.curation import curate
from app.orchestration.traces import export
from scripts.compare_planners import _rules, evaluate
from scripts.migrate import apply_migrations

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run")


@pytest.fixture(scope="module")
def database():
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn, DIMENSION)
    db = Database(URL, DIMENSION, pool_max_size=8)
    yield db
    db.close()


def exported(*teams: Team) -> list[dict]:
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return export(conn, [team.workspace_id for team in teams])


def approved(team: Team, goal: str) -> dict:
    return team.finish(team.start(goal))


def by_goal(traces: list[dict], words: str) -> dict:
    return next(t for t in traces if words in (t["goal"] or ""))


def test_only_named_workspaces_and_no_names_addresses_or_result_text(database) -> None:
    team, other = Team(database), Team(database)
    approved(team, "Fix the sign-up bug")
    approved(team, "Email jane@example.com the release notes, Priya says so")
    approved(team, "Update the CRM account Globex with a note")
    approved(other, "Fix the other team's bug")

    traces = exported(team)

    text = json.dumps(traces)
    assert len(traces) == 3 and "other team" not in text
    for private in ("jane@example.com", "Priya", "Globex", str(team.workspace_id), team.token):
        assert private not in text
    assert by_goal(traces, "sign-up")["private_data_removed"] is False
    assert by_goal(traces, "release notes")["private_data_removed"] is True
    assert all("result" not in step and "details" not in step for step in traces[0]["tasks"])
    assert {event["by"] for t in traces for event in t["events"]} <= {
        "owner", "approver", "system", "agent:research", "agent:engineering", "agent:qa",
        "agent:operations",
    }
    with database.connection() as conn:
        noted = conn.execute(
            "SELECT details FROM audit_events WHERE workspace_id = %s AND event = %s",
            (team.workspace_id, "traces_exported"),
        ).fetchone()
    assert noted["details"] == {"runs": 3}


def test_a_run_that_saw_a_confidential_decision_keeps_no_text(database) -> None:
    team = Team(database)
    approved(team, "Fix the billing bug")
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute(
            """
            UPDATE orchestration_tasks SET result = %s::JSONB
            WHERE tool = 'memory.search' AND run_id IN
                (SELECT id FROM orchestration_runs WHERE workspace_id = %s)
            """,
            ('{"decisions": [{"id": "0", "data_class": "confidential", "content": "secret"}]}',
             team.workspace_id),
        )

    [record] = exported(team)

    assert record["goal"] is None and record["text_withheld"] == "saw_sensitive_decisions"
    assert all(step["arguments"] is None for step in record["tasks"])
    assert "billing" not in json.dumps(record) and "secret" not in json.dumps(record)


def test_from_runs_to_a_comparison(database) -> None:
    team = Team(database)
    approved(team, "Fix the export bug")
    run = team.start("Fix the search bug and tell the team")
    team.decide(run, "jira.create_issue", approve=False)
    assert find(team.get(run), "jira.create_issue")["status"] == "rejected"
    team.service.create(team.owner, "Fix a bug that is never started")  # not finished

    traces = exported(team)
    result = curate(traces)

    assert len(traces) == 2
    assert [t["goal"] for t in result["examples"]] == ["Fix the export bug"]
    assert [t["goal"] for t in result["counter_examples"]] == [
        "Fix the search bug and tell the team"
    ]
    assert curate(exported(team)) == result  # the same runs give the same data
    scores = evaluate(_rules, result["examples"], result["counter_examples"])
    assert sum(part["rejected_actions_repeated"] for part in scores.values()) == 1
    assert [p["exact_match"] for p in scores.values() if p["examples"]] == [1.0]
