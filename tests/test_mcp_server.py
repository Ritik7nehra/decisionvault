from __future__ import annotations

import asyncio
import io
import json
import urllib.error

import pytest
from mcp.client import Client

from scripts import mcp_server

OAUTH = {
    "id": "a",
    "status": "active",
    "memory_type": "decision",
    "subject": "auth",
    "content": "Use OAuth.",
}
TOKEN = "secret-workspace-token-0123456789"


def use(tool: str, **arguments) -> tuple[str, bool]:
    async def run():
        async with Client(mcp_server.server) as client:
            return await client.call_tool(tool, arguments)

    result = asyncio.run(run())
    return result.content[0].text, bool(result.is_error)


def reply_with(monkeypatch: pytest.MonkeyPatch, reply: object) -> list[tuple[str, dict]]:
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        mcp_server, "post", lambda path, payload: sent.append((path, payload)) or reply
    )
    return sent


def configure(monkeypatch: pytest.MonkeyPatch, url: str = "https://vault.example") -> None:
    monkeypatch.setenv("DECISIONVAULT_URL", url)
    monkeypatch.setenv("DECISIONVAULT_WORKSPACE_ID", "00000000-0000-0000-0000-000000000000")
    monkeypatch.setenv("DECISIONVAULT_WORKSPACE_TOKEN", TOKEN)


def test_no_tool_can_approve_a_change_or_start_a_run() -> None:
    async def run():
        async with Client(mcp_server.server) as client:
            return await client.list_tools()

    names = {tool.name for tool in asyncio.run(run()).tools}
    assert names == {
        "check_decision",
        "list_decisions",
        "record_decision",
        "plan_goal",
        "orchestration_status",
        "my_handoffs",
        "report_handoff",
    }


def test_check_reports_the_conflict_and_records_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    sent = reply_with(
        monkeypatch, {"conflicting_memory_ids": ["a"], "retrieved_memories": [OAUTH]}
    )

    text, failed = use("check_decision", change="Remove OAuth")

    assert not failed
    assert text.startswith("CONFLICT") and "Use OAuth." in text
    assert sent == [
        ("/api/chat", {"message": "Proposed change: Remove OAuth", "record_memory": False})
    ]


def test_a_replacement_is_reported_as_waiting_for_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    saved = {
        "status": "proposed",
        "subject": "auth",
        "content": "Use JWT.",
        "replaces_memory_ids": ["a"],
    }
    reply_with(monkeypatch, {"memory_write": saved, "retrieved_memories": [OAUTH]})

    text, _ = use("record_decision", statement="We are replacing OAuth with JWT.")

    assert text.startswith("PROPOSED, not in effect yet")
    assert "Use OAuth." in text and "person has to approve" in text


def test_a_refused_record_is_said_plainly(monkeypatch: pytest.MonkeyPatch) -> None:
    reply_with(
        monkeypatch,
        {"memory_write": None, "conflicting_memory_ids": ["a"], "retrieved_memories": [OAUTH]},
    )

    text, _ = use("record_decision", statement="Maybe JWT?")

    assert text.startswith("NOT SAVED")


def test_history_is_left_out_unless_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    reply_with(monkeypatch, [OAUTH, {**OAUTH, "status": "superseded", "content": "Use keys."}])

    assert "Use keys." not in use("list_decisions")[0]
    assert "Use keys." in use("list_decisions", include_history=True)[0]


def test_an_error_never_repeats_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    configure(monkeypatch)
    body = json.dumps({"detail": [{"input": TOKEN, "msg": "too short"}]}).encode()

    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 422, "bad", {}, io.BytesIO(body))

    monkeypatch.setattr(mcp_server.urllib.request, "urlopen", refuse)

    text, failed = use("list_decisions")

    assert failed and "422" in text
    assert TOKEN not in text


def test_the_token_is_not_sent_over_plain_http(monkeypatch: pytest.MonkeyPatch) -> None:
    configure(monkeypatch, url="http://vault.example")
    monkeypatch.setattr(
        mcp_server.urllib.request, "urlopen", lambda *a, **k: pytest.fail("request was sent")
    )

    text, failed = use("list_decisions")

    assert failed and "https://" in text


def test_missing_settings_are_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DECISIONVAULT_URL", raising=False)

    text, failed = use("list_decisions")

    assert failed and "DECISIONVAULT_URL" in text


def test_planning_a_goal_runs_nothing_and_shows_what_needs_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = {
        "step": "t1",
        "plan_version": 1,
        "status": "pending",
        "role": "operations",
        "title": "Tell the team",
        "tool": "teams.post_message",
        "needs_approval": True,
        "simulated": True,
    }
    run = {
        "id": "r1",
        "status": "planned",
        "goal": "Announce it",
        "plan_version": 1,
        "conflicts": [],
        "notes": [],
        "tasks": [task],
    }
    sent = reply_with(monkeypatch, run)

    text, failed = use("plan_goal", goal="Announce it")

    assert not failed
    assert [path for path, _ in sent] == ["/api/orchestrations"]
    assert "simulated, needs a person's approval" in text
    assert "Nothing has run" in text
