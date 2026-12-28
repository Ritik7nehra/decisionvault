"""Tests against a real CockroachDB.

They run the migrations, so point them only at a disposable database:

    TEST_DATABASE_URL='postgresql://root@localhost:26257/defaultdb?sslmode=disable' pytest
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import psycopg
import pytest

from app.agent import DecisionAgent
from app.ai import DeterministicAIService
from app.db import (
    Database,
    MemoryConflictError,
    MemoryNotFoundError,
    RateLimitError,
    WorkspaceAuthenticationError,
    memory_search_sql,
)
from app.usage import add_usage
from scripts.migrate import apply_migrations

URL = os.getenv("TEST_DATABASE_URL", "")
DIMENSION = 256

pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run")

ai = DeterministicAIService(DIMENSION)


@pytest.fixture(scope="module")
def migrated() -> None:
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("SET CLUSTER SETTING feature.vector_index.enabled = true")
        apply_migrations(conn, DIMENSION)
        apply_migrations(conn, DIMENSION)  # running twice must be safe


def make_database(**limits: int) -> Database:
    values = {"chat_limit_per_workspace_hourly": 10_000, "chat_limit_daily": 1_000_000}
    return Database(URL, DIMENSION, **(values | limits))


@pytest.fixture
def database(migrated: None):
    db = make_database()
    yield db
    db.close()


def new_workspace(db: Database) -> tuple[UUID, str]:
    workspace = db.create_workspace("integration test")
    return workspace["id"], workspace["workspace_token"]


def make_agent(db: Database) -> DecisionAgent:
    return DecisionAgent(database=db, ai_service=ai, history_limit=10, memory_top_k=5)


OLD = "Decision: We will use OAuth for authentication."
NEW = "We are switching authentication to JWT and removing OAuth."


def propose_replacements(db: Database, count: int = 1):
    """Record a decision, then contradict it `count` times in fresh sessions."""
    workspace_id, token = new_workspace(db)
    agent = make_agent(db)
    ids = {"workspace_id": workspace_id, "workspace_token": token, "conversation_id": None}
    first = agent.chat(**ids, message=OLD)
    later = [agent.chat(**ids, message=NEW) for _ in range(count)]
    assert first.memory_write is not None
    proposals = [turn.memory_write for turn in later]
    return workspace_id, token, first.memory_write.id, proposals


def statuses(db: Database, workspace_id: UUID, token: str) -> list[str]:
    return sorted(row["status"] for row in db.list_memories(workspace_id, token, limit=10))


def test_replacement_waits_for_approval(database: Database) -> None:
    workspace_id, token, old_id, [proposal] = propose_replacements(database)

    assert proposal.status == "proposed"
    assert proposal.replaces_memory_ids == [old_id]
    assert statuses(database, workspace_id, token) == ["active", "proposed"]
    # Until it is approved, only the old decision is retrieved.
    found = database.search_memories(workspace_id, token, ai.embed(NEW), limit=5)
    assert [row["id"] for row in found] == [old_id]

    result = database.resolve_proposal(workspace_id, token, proposal.id, approve=True)

    assert result["superseded_memory_ids"] == [old_id]
    assert statuses(database, workspace_id, token) == ["active", "superseded"]
    found = database.search_memories(workspace_id, token, ai.embed(NEW), limit=5)
    assert [row["id"] for row in found] == [proposal.id]


def test_rejecting_keeps_the_current_decision(database: Database) -> None:
    workspace_id, token, _, [proposal] = propose_replacements(database)

    database.resolve_proposal(workspace_id, token, proposal.id, approve=False)

    assert statuses(database, workspace_id, token) == ["active", "rejected"]
    with pytest.raises(MemoryConflictError, match="already rejected"):
        database.resolve_proposal(workspace_id, token, proposal.id, approve=True)


def test_another_workspace_cannot_resolve_a_proposal(database: Database) -> None:
    _, _, _, [proposal] = propose_replacements(database)
    other_id, other_token = new_workspace(database)

    with pytest.raises(MemoryNotFoundError):
        database.resolve_proposal(other_id, other_token, proposal.id, approve=True)


def test_concurrent_approvals_leave_one_active_decision(database: Database) -> None:
    workspace_id, token, _, proposals = propose_replacements(database, count=2)

    def approve(proposal) -> str:
        try:
            database.resolve_proposal(workspace_id, token, proposal.id, approve=True)
        except MemoryConflictError:
            return "refused"
        return "approved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(approve, proposals))

    assert outcomes == ["approved", "refused"]
    assert statuses(database, workspace_id, token) == ["active", "proposed", "superseded"]


def test_vector_index_can_serve_the_memory_search(database: Database) -> None:
    """Forcing the index fails if it cannot serve the query.

    On a small table the optimizer rightly prefers a scan, so its free choice is not asserted.
    """
    workspace_id, _ = new_workspace(database)
    vector = database._vector_literal(ai.embed("authentication"))
    query = memory_search_sql(DIMENSION).replace(
        "FROM memories", "FROM memories@memory_active_embedding_idx"
    )
    with psycopg.connect(URL) as conn:
        cursor = psycopg.ClientCursor(conn)
        cursor.execute("EXPLAIN " + query, (vector, workspace_id, vector, 5))
        plan = "\n".join(row[0] for row in cursor.fetchall())

    assert "vector search" in plan, plan


def test_search_finds_old_decisions_by_words(database: Database) -> None:
    workspace_id, token, old_id, [proposal] = propose_replacements(database)
    database.resolve_proposal(workspace_id, token, proposal.id, approve=True)
    query = "OAuth"

    active = database.search_memories(
        workspace_id, token, ai.embed(query), limit=5, text=query
    )
    everything = database.search_memories(
        workspace_id, token, ai.embed(query), limit=5, text=query, include_history=True
    )

    assert [row["id"] for row in active] == [proposal.id]
    assert {row["id"] for row in everything} == {old_id, proposal.id}
    assert all(row["matched_by"] == ["meaning", "words"] for row in everything)


@pytest.mark.parametrize("query", ["the and of", "?!&|", "';--", "zzzz"])
def test_search_without_usable_words_still_answers(database: Database, query: str) -> None:
    workspace_id, token, old_id, _ = propose_replacements(database)

    found = database.search_memories(
        workspace_id, token, ai.embed("authentication"), limit=5, text=query
    )

    assert [row["id"] for row in found] == [old_id]
    assert found[0]["matched_by"] == ["meaning"]


def test_a_long_question_is_ranked_by_meaning_alone(database: Database) -> None:
    workspace_id, token, _, _ = propose_replacements(database)
    question = "what did we decide about OAuth for authentication"

    found = database.search_memories(
        workspace_id, token, ai.embed(question), limit=5, text=question
    )

    assert found
    assert all(row["matched_by"] == ["meaning"] for row in found)


def test_word_search_stays_inside_the_workspace(database: Database) -> None:
    propose_replacements(database)
    other_id, other_token = new_workspace(database)

    found = database.search_memories(
        other_id, other_token, ai.embed("OAuth"), limit=5, text="OAuth", include_history=True
    )

    assert found == []


def test_workspace_hourly_limit(migrated: None) -> None:
    db = make_database(chat_limit_per_workspace_hourly=2)
    try:
        workspace_id, token = new_workspace(db)
        for message in ("one", "two"):
            db.prepare_turn(workspace_id, token, None, message, 10)
        with pytest.raises(RateLimitError, match="hourly"):
            db.prepare_turn(workspace_id, token, None, "three", 10)
        with pytest.raises(WorkspaceAuthenticationError):
            db.prepare_turn(workspace_id, "x" * 32, None, "three", 10)
    finally:
        db.close()


def test_daily_limit_covers_every_workspace(migrated: None) -> None:
    db = make_database(chat_limit_daily=1)
    try:
        first_id, first_token = new_workspace(db)
        second_id, second_token = new_workspace(db)
        with pytest.raises(RateLimitError, match="daily"):
            db.prepare_turn(first_id, first_token, None, "one", 10)
            db.prepare_turn(second_id, second_token, None, "two", 10)
    finally:
        db.close()


class CountingAI(DeterministicAIService):
    def embed(self, text: str) -> list[float]:
        add_usage(embedding_tokens=3)
        return super().embed(text)


class BrokenAI(CountingAI):
    def plan(self, **_: object):
        raise RuntimeError("no reply")


def test_usage_summary_adds_up_one_workspace_only(database: Database) -> None:
    workspace_id, token = new_workspace(database)
    other_id, other_token = new_workspace(database)

    def turn(service: DeterministicAIService, message: str) -> None:
        DecisionAgent(
            database=database, ai_service=service, history_limit=10, memory_top_k=5
        ).chat(
            workspace_id=workspace_id,
            workspace_token=token,
            conversation_id=None,
            message=message,
        )

    turn(CountingAI(DIMENSION), OLD)  # embeds the question and the stored memory
    turn(CountingAI(DIMENSION), "What did we choose?")
    with pytest.raises(RuntimeError):
        turn(BrokenAI(DIMENSION), "Hello")

    summary = database.usage_summary(workspace_id, token, hours=1)
    assert summary["turns"] == 3
    assert summary["failed_turns"] == 1
    assert summary["embedding_tokens"] == 12
    assert summary["median_latency_ms"] is not None
    assert summary["p95_latency_ms"] >= summary["median_latency_ms"]

    empty = database.usage_summary(other_id, other_token, hours=1)
    assert empty["turns"] == 0 and empty["median_latency_ms"] is None

    # A run saved before tokens were recorded has no measurements. It is not counted.
    with database._get_pool().connection() as conn:
        conn.execute(
            """
            UPDATE agent_runs SET embed_ms = NULL, input_tokens = NULL
            WHERE status = 'failed' AND conversation_id IN
                (SELECT id FROM conversations WHERE workspace_id = %s)
            """,
            (workspace_id,),
        )
    measured = database.usage_summary(workspace_id, token, hours=1)
    assert measured["turns"] == 2 and measured["failed_turns"] == 0
    with pytest.raises(WorkspaceAuthenticationError):
        database.usage_summary(workspace_id, other_token, hours=1)


def test_search_endpoint_over_the_real_database(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AI_MODE", "deterministic")
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main, "database", database)
    monkeypatch.setattr(main, "ai_service", ai)
    workspace_id, token, old_id, [proposal] = propose_replacements(database)
    body = {"workspace_id": str(workspace_id), "workspace_token": token, "query": "OAuth"}
    client = TestClient(main.app)

    found = client.post("/api/memories/search", json=body)
    wrong_key = client.post("/api/memories/search", json=body | {"workspace_token": "x" * 32})

    assert found.status_code == 200
    assert {row["id"] for row in found.json()} == {str(old_id), str(proposal.id)}
    assert all("words" in row["matched_by"] for row in found.json())
    assert wrong_key.status_code == 403
