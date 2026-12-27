from __future__ import annotations

import math
from datetime import UTC
from uuid import uuid4

import pytest

from app.ai import AIServiceError, DeterministicAIService, parse_agent_plan


def test_parse_agent_plan_accepts_fenced_json() -> None:
    plan = parse_agent_plan(
        """```json
        {
          "assistant_response": "Stored.",
          "memory_action": {
            "store": true,
            "memory_type": "decision",
            "subject": "authentication",
            "content": "Use OAuth with PKCE.",
            "stance": "adopt",
            "importance": 4,
            "confidence": 0.9,
            "conflict_memory_ids": [],
            "supersedes_memory_ids": [],
            "rationale": "Durable architecture decision"
          }
        }
        ```"""
    )
    assert plan.memory_action.store is True
    assert plan.memory_action.subject == "authentication"


def test_parse_agent_plan_accepts_empty_fields_when_nothing_is_saved() -> None:
    plan = parse_agent_plan(
        '{"assistant_response": "This conflicts with M1.", "memory_action": {'
        '"store": false, "memory_type": "none", "subject": null, "content": null, '
        '"stance": null, "importance": 0, "confidence": 0.0, '
        '"conflict_memory_ids": ["M1"], "supersedes_memory_ids": [], "rationale": null}}'
    )
    assert plan.memory_action.store is False
    assert plan.memory_action.subject == ""
    assert plan.memory_action.importance == 1
    assert plan.memory_action.conflict_memory_ids == ["M1"]


def test_parse_agent_plan_accepts_a_bare_none() -> None:
    plan = parse_agent_plan(
        '```json\n{"assistant_response": "No conflict.", "memory_action": {\n'
        '"store": none,\n"memory_type": none,\n"conflict_memory_ids": []\n}}\n```'
    )
    assert plan.memory_action.store is False
    assert plan.memory_action.memory_type == "none"


def test_parse_agent_plan_saves_nothing_under_an_unknown_memory_type() -> None:
    plan = parse_agent_plan(
        '{"assistant_response": "Noted.", "memory_action": {"store": true, '
        '"memory_type": "proposal", "content": "Maybe use API keys."}}'
    )
    assert plan.memory_action.memory_type == "none"


def test_parse_agent_plan_still_requires_an_answer() -> None:
    with pytest.raises(AIServiceError):
        parse_agent_plan('{"memory_action": {"store": false}}')


@pytest.mark.parametrize(("supersedes", "saved"), [([], False), (["M1"], True)])
def test_a_contradiction_is_saved_only_when_the_user_commits(
    supersedes: list[str], saved: bool
) -> None:
    from app.agent import DecisionAgent
    from app.models import AgentPlan, MemoryAction

    plan = AgentPlan(
        assistant_response="That conflicts with M1.",
        memory_action=MemoryAction(
            store=True,
            memory_type="decision",
            content="Use API keys.",
            conflict_memory_ids=["M1"],
            supersedes_memory_ids=supersedes,
        ),
    )
    memories = [{"id": uuid4(), "label": "M1"}]

    action = DecisionAgent._normalize_plan(plan, memories, "What about API keys?").memory_action

    assert action.store is saved
    assert action.conflict_memory_ids == [str(memories[0]["id"])]


def test_deterministic_embedding_is_normalized_and_fixed_size() -> None:
    service = DeterministicAIService(256)
    vector = service.embed("OAuth authentication with PKCE")
    assert len(vector) == 256
    norm = math.sqrt(sum(value * value for value in vector))
    assert norm == pytest.approx(1.0)


def test_deterministic_agent_flags_explicit_switch() -> None:
    service = DeterministicAIService(256)
    memory_id = uuid4()
    plan = service.plan(
        message="We are switching authentication to JWT-only and removing OAuth.",
        history=[],
        memories=[
            {
                "id": memory_id,
                "label": "M1",
                "subject": "authentication",
                "content": "Use OAuth 2.1 with PKCE.",
            }
        ],
    )
    assert plan.memory_action.store is True
    assert plan.memory_action.conflict_memory_ids == ["M1"]
    assert plan.memory_action.supersedes_memory_ids == ["M1"]


def test_agent_loop_retrieves_conflict_and_proposes_replacement() -> None:
    from datetime import datetime
    from types import SimpleNamespace

    from app.agent import DecisionAgent
    from app.models import AgentPlan, MemoryAction

    workspace_id = uuid4()
    conversation_id = uuid4()
    user_message_id = uuid4()
    old_memory_id = uuid4()
    new_memory_id = uuid4()
    assistant_message_id = uuid4()
    agent_run_id = uuid4()
    now = datetime.now(UTC)

    class FakeDatabase:
        committed_plan: dict | None = None

        def prepare_turn(self, **_: object) -> SimpleNamespace:
            return SimpleNamespace(
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                user_message_id=user_message_id,
                history=[],
            )

        def search_memories(self, **_: object) -> list[dict]:
            return [
                {
                    "id": old_memory_id,
                    "memory_type": "decision",
                    "subject": "authentication",
                    "content": "Use OAuth 2.1 with PKCE; reject JWT-only authentication.",
                    "stance": "adopt",
                    "status": "active",
                    "importance": 5,
                    "confidence": 0.95,
                    "created_at": now,
                    "updated_at": now,
                    "superseded_by_id": None,
                    "similarity": 0.91,
                }
            ]

        def commit_turn(self, **kwargs: object) -> dict:
            self.committed_plan = kwargs["plan"]  # type: ignore[index]
            assert kwargs["retrieved_memory_ids"] == [old_memory_id]
            assert len(kwargs["memory_embedding"]) == 256  # type: ignore[arg-type]
            return {
                "assistant_message_id": assistant_message_id,
                "agent_run_id": agent_run_id,
                "new_memory_id": new_memory_id,
                "pending_replacement_ids": [old_memory_id],
            }

        def record_failed_run(self, **_: object) -> None:
            raise AssertionError("successful loop must not record a failed run")

    class FakeAIService:
        model_id = "fake-chat"
        embedding_model_id = "fake-embedding"

        def embed(self, _: str) -> list[float]:
            return [0.0] * 255 + [1.0]

        def plan(self, **_: object) -> AgentPlan:
            return AgentPlan(
                assistant_response="Conflict detected with M1; replacing the prior decision.",
                memory_action=MemoryAction(
                    store=True,
                    memory_type="decision",
                    subject="authentication",
                    content="Use JWT-only authentication and remove OAuth.",
                    stance="adopt",
                    importance=5,
                    confidence=0.9,
                    conflict_memory_ids=["M1", "M99"],
                    supersedes_memory_ids=["M1", "M99"],
                    rationale="The user explicitly committed to a replacement.",
                ),
            )

    database = FakeDatabase()
    agent = DecisionAgent(
        database=database,  # type: ignore[arg-type]
        ai_service=FakeAIService(),  # type: ignore[arg-type]
        history_limit=10,
        memory_top_k=5,
    )
    result = agent.chat(
        workspace_id=workspace_id,
        workspace_token="token-with-sufficient-length",
        conversation_id=None,
        message="Switch to JWT-only and remove OAuth.",
    )

    assert result.conflict_detected is True
    assert result.memory_write is not None
    assert result.memory_write.status == "proposed"
    assert result.memory_write.replaces_memory_ids == [old_memory_id]
    assert result.retrieved_memories[0].id == old_memory_id
    assert database.committed_plan is not None
    action = database.committed_plan["memory_action"]
    assert action["conflict_memory_ids"] == [str(old_memory_id)]
    assert action["supersedes_memory_ids"] == [str(old_memory_id)]


def test_check_only_reports_the_conflict_without_writing_memory() -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from app.agent import DecisionAgent

    old_id = uuid4()
    now = datetime.now(UTC)
    committed: dict = {}

    class FakeDatabase:
        def prepare_turn(self, **_: object) -> SimpleNamespace:
            return SimpleNamespace(conversation_id=uuid4(), user_message_id=uuid4(), history=[])

        def search_memories(self, **_: object) -> list[dict]:
            return [
                {
                    "id": old_id,
                    "memory_type": "decision",
                    "subject": "authentication",
                    "content": "Use OAuth.",
                    "stance": "adopt",
                    "status": "active",
                    "importance": 3,
                    "confidence": 0.9,
                    "created_at": now,
                    "updated_at": now,
                    "superseded_by_id": None,
                    "similarity": 0.8,
                }
            ]

        def commit_turn(self, **kwargs: object) -> dict:
            committed.update(kwargs)
            return {
                "assistant_message_id": uuid4(),
                "agent_run_id": uuid4(),
                "new_memory_id": None,
                "pending_replacement_ids": [],
            }

    agent = DecisionAgent(
        database=FakeDatabase(),  # type: ignore[arg-type]
        ai_service=DeterministicAIService(256),
        history_limit=10,
        memory_top_k=5,
    )
    result = agent.chat(
        workspace_id=uuid4(),
        workspace_token="token-with-sufficient-length",
        conversation_id=None,
        message="Switch authentication to JWT and remove OAuth.",
        record_memory=False,
    )

    assert result.conflicting_memory_ids == [old_id]
    assert result.memory_write is None
    assert committed["memory_embedding"] is None
    assert committed["plan"]["memory_action"]["store"] is False
