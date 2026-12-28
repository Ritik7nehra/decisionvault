from __future__ import annotations

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

os.environ["AI_MODE"] = "deterministic"

from app import main  # noqa: E402
from app.ai import AIServiceError  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db import MemoryConflictError, RateLimitError  # noqa: E402

client = TestClient(main.app)


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (MemoryConflictError("changed elsewhere"), 409, "memory_conflict"),
        (RateLimitError("limit reached"), 429, "rate_limit"),
        (AIServiceError("denied for arn:aws:iam::123456789012:role/x"), 502, "ai_service"),
    ],
)
def test_chat_errors_are_mapped_without_provider_details(
    monkeypatch: pytest.MonkeyPatch, error: Exception, status: int, code: str
) -> None:
    def fail(**_: object) -> None:
        raise error

    monkeypatch.setattr(main.agent, "chat", fail)
    response = client.post(
        "/api/chat",
        json={"workspace_id": str(uuid4()), "workspace_token": "t" * 32, "message": "hello"},
    )

    assert response.status_code == status
    assert response.json()["code"] == code
    assert "123456789012" not in response.text


def test_mcp_inspector_is_off_unless_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_INSPECTOR_ENABLED", raising=False)
    assert Settings(_env_file=None).mcp_inspector_enabled is False


def test_lambda_handler_runs_migrations_only_for_the_setup_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import migrate

    ran: list[str] = []
    monkeypatch.setattr(migrate, "main", lambda: ran.append("migrate") or 0)
    monkeypatch.setattr(main, "_http_handler", lambda event, context: {"statusCode": 200})

    assert main.handler({"decisionvault_task": "migrate"}, None) == {"exit_code": 0}
    web_request = {"version": "2.0", "body": '{"decisionvault_task": "migrate"}'}
    assert main.handler(web_request, None) == {"statusCode": 200}
    assert ran == ["migrate"]


@pytest.mark.parametrize(
    ("env_url", "expected"), [("", "postgresql://from-s3"), ("postgresql://direct", "direct")]
)
def test_database_url_can_come_from_a_private_s3_object(
    monkeypatch: pytest.MonkeyPatch, env_url: str, expected: str
) -> None:
    from app import config

    monkeypatch.setenv("DATABASE_URL", env_url)
    monkeypatch.setenv("DATABASE_URL_S3", "s3://bucket/key")
    monkeypatch.setattr(config, "read_private_s3_text", lambda uri: "postgresql://from-s3")
    config.get_settings.cache_clear()
    try:
        assert config.get_settings().database_url.endswith(expected.removeprefix("postgresql://"))
    finally:
        config.get_settings.cache_clear()
