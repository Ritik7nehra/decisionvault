from __future__ import annotations

import os
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

os.environ["AI_MODE"] = "deterministic"

from app import main  # noqa: E402
from app.ai import AIServiceError  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db import (  # noqa: E402
    MemoryConflictError,
    RateLimitError,
    WorkspaceAuthenticationError,
)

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


def test_search_checks_the_workspace_before_paying_for_an_embedding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    embedded: list[str] = []

    def refuse(*_: object) -> None:
        raise WorkspaceAuthenticationError("Invalid workspace credentials")

    monkeypatch.setattr(main.database, "verify_workspace", refuse)
    monkeypatch.setattr(main.ai_service, "embed", lambda text: embedded.append(text))
    response = client.post(
        "/api/memories/search",
        json={"workspace_id": str(uuid4()), "workspace_token": "t" * 32, "query": "PKCE"},
    )

    assert response.status_code == 403
    assert embedded == []


@pytest.mark.parametrize("query", ["", "   ", "x" * 501])
def test_search_rejects_blank_and_oversized_queries(query: str) -> None:
    response = client.post(
        "/api/memories/search",
        json={"workspace_id": str(uuid4()), "workspace_token": "t" * 32, "query": query},
    )

    assert response.status_code == 422


def test_page_files_are_revalidated_after_a_release() -> None:
    assert client.get("/theme.js").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/api/config").headers


@pytest.mark.skipif(
    not (main.STATIC_DIR / "index.html").is_file(), reason="the web page is not built"
)
def test_the_built_page_fits_the_content_security_policy() -> None:
    page = client.get("/")

    assert page.status_code == 200
    assert "script-src 'self'; style-src 'self'" in page.headers["content-security-policy"]
    assert '<div id="root">' in page.text
    # The policy refuses inline scripts and styles, so the build must not produce any.
    assert not re.search(r"<script(?![^>]*\bsrc=)|<style|\sstyle=|\son[a-z]+=", page.text)
    for path in re.findall(r'(?:src|href)="(/[^"]+)"', page.text):
        asset = client.get(path)
        assert asset.status_code == 200, path
        expected = "immutable" if path.startswith("/assets/") else "no-cache"
        assert expected in asset.headers["cache-control"], path
    assert client.get("/assets/missing.js").headers["cache-control"] == "no-cache"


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
