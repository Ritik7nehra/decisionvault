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
