from __future__ import annotations

import io
import json
import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import ai, main
from app.agent import DecisionAgent
from app.ai import AIServiceError, BedrockAIService, DeterministicAIService
from app.usage import TokenUsage, add_usage, model_cost_usd, track_usage

SECRET_MESSAGE = "Decision: the launch code name is Aurora."


class FakeBedrock:
    """Replies shaped like the real ones, with their token counts."""

    def __init__(self, reply: str) -> None:
        self.reply = reply

    def invoke_model(self, **_: object) -> dict:
        body = {"embedding": [0.1] * 4, "inputTextTokenCount": 7}
        return {"body": io.BytesIO(json.dumps(body).encode())}

    def converse(self, **_: object) -> dict:
        return {
            "output": {"message": {"content": [{"text": self.reply}]}},
            "usage": {"inputTokens": 500, "outputTokens": 40, "totalTokens": 540},
        }


def bedrock(monkeypatch: pytest.MonkeyPatch, reply: str) -> BedrockAIService:
    monkeypatch.setattr(ai.boto3, "client", lambda *args, **kwargs: FakeBedrock(reply))
    return BedrockAIService(
        region="us-east-2", model_id="m", embedding_model_id="e", embedding_dimension=4
    )


def test_bedrock_token_counts_are_collected(monkeypatch: pytest.MonkeyPatch) -> None:
    service = bedrock(monkeypatch, '{"assistant_response": "ok"}')

    with track_usage() as usage:
        service.embed("one")
        service.embed("two")
        service.plan(message="hi", history=[], memories=[])

    assert usage == TokenUsage(input_tokens=500, output_tokens=40, embedding_tokens=14)


def test_a_reply_that_cannot_be_used_is_still_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    service = bedrock(monkeypatch, "not json")

    with track_usage() as usage, pytest.raises(AIServiceError):
        service.plan(message="hi", history=[], memories=[])

    assert usage.input_tokens == 500


def test_counts_outside_a_turn_are_ignored() -> None:
    add_usage(input_tokens=5)
    with track_usage() as usage:
        pass

    assert usage == TokenUsage()


def test_cost_uses_prices_per_million_tokens() -> None:
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=100_000, embedding_tokens=500_000)

    cost = model_cost_usd(usage, input_price=0.33, output_price=2.75, embedding_price=0.02)

    assert cost == pytest.approx(0.33 + 0.275 + 0.01)


class FakeDatabase:
    def __init__(self) -> None:
        self.saved: dict = {}

    def prepare_turn(self, **_: object) -> SimpleNamespace:
        return SimpleNamespace(
            workspace_id=uuid4(), conversation_id=uuid4(), user_message_id=uuid4(), history=[]
        )

    def search_memories(self, **_: object) -> list[dict]:
        return []

    def commit_turn(self, **kwargs: object) -> dict:
        self.saved = kwargs
        return {
            "assistant_message_id": uuid4(),
            "agent_run_id": uuid4(),
            "new_memory_id": uuid4(),
            "pending_replacement_ids": [],
        }

    def record_failed_run(self, **kwargs: object) -> None:
        self.saved = kwargs


class CountingAI(DeterministicAIService):
    def embed(self, text: str) -> list[float]:
        add_usage(embedding_tokens=3)
        return super().embed(text)


class BrokenAI(CountingAI):
    def plan(self, **_: object):
        raise AIServiceError("no reply")


def run_turn(database: FakeDatabase, service: DeterministicAIService) -> None:
    DecisionAgent(
        database=database, ai_service=service, history_limit=10, memory_top_k=5
    ).chat(
        workspace_id=uuid4(),
        workspace_token="t" * 32,
        conversation_id=None,
        message=SECRET_MESSAGE,
    )


def test_a_turn_is_saved_and_logged_without_its_text(caplog: pytest.LogCaptureFixture) -> None:
    database = FakeDatabase()

    with caplog.at_level(logging.INFO, logger="decisionvault"):
        run_turn(database, CountingAI(256))

    metrics = database.saved["metrics"]
    assert metrics["embedding_tokens"] == 6  # the question and the stored memory
    assert set(metrics) == {
        "embed_ms",
        "search_ms",
        "plan_ms",
        "input_tokens",
        "output_tokens",
        "embedding_tokens",
    }
    line = json.loads(caplog.records[-1].getMessage())
    assert line["event"] == "chat_turn" and line["status"] == "completed"
    assert "Aurora" not in caplog.text and "t" * 32 not in caplog.text


def test_a_failed_turn_keeps_what_it_spent(caplog: pytest.LogCaptureFixture) -> None:
    database = FakeDatabase()

    with caplog.at_level(logging.INFO, logger="decisionvault"), pytest.raises(AIServiceError):
        run_turn(database, BrokenAI(256))

    assert database.saved["metrics"]["embedding_tokens"] == 3
    assert json.loads(caplog.records[-1].getMessage())["status"] == "failed"


def test_usage_route_adds_the_cost_estimate(monkeypatch: pytest.MonkeyPatch) -> None:
    summary = {
        "turns": 2,
        "failed_turns": 0,
        "median_latency_ms": 900,
        "p95_latency_ms": 1400,
        "avg_embed_ms": 100,
        "avg_search_ms": 20,
        "avg_plan_ms": 700,
        "input_tokens": 1_000_000,
        "output_tokens": 0,
        "embedding_tokens": 0,
    }
    monkeypatch.setattr(main.database, "usage_summary", lambda **_: summary)

    response = TestClient(main.app).post(
        "/api/usage", json={"workspace_id": str(uuid4()), "workspace_token": "t" * 32}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["hours"] == 24
    assert body["estimated_model_cost_usd"] == pytest.approx(
        main.settings.price_input_per_million
    )
