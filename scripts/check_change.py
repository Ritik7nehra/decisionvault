#!/usr/bin/env python3
"""Ask DecisionVault whether a proposed change contradicts a recorded decision.

Prints a Markdown report when it does and prints nothing when it does not. It writes no
memory. It uses only the standard library, so CI needs no install step.

Environment: DECISIONVAULT_URL, DECISIONVAULT_WORKSPACE_ID, DECISIONVAULT_WORKSPACE_TOKEN,
CHANGE_TITLE and CHANGE_BODY.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

MAX_CHARS = 6000  # the server's message limit


def build_message(title: str, body: str) -> str:
    return f"Proposed change: {title.strip()}\n\n{body.strip()}".strip()[:MAX_CHARS]


def quote(text: str) -> str:
    # A zero-width space stops recorded text from notifying people when posted as a comment.
    return " ".join(text.split()).replace("@", "@\u200b").replace("<", "&lt;")


def build_report(response: dict[str, Any]) -> str:
    conflicting = set(response.get("conflicting_memory_ids", []))
    found = [m for m in response.get("retrieved_memories", []) if m["id"] in conflicting]
    if not found:
        return ""
    lines = [
        "### DecisionVault: this change may contradict a recorded decision",
        "",
        *[f"- **{quote(m['subject'])}**: {quote(m['content'])}" for m in found],
        "",
        "If the decision should change, record that in DecisionVault and approve the replacement.",
    ]
    return "\n".join(lines)


def main() -> int:
    try:
        url = os.environ["DECISIONVAULT_URL"].rstrip("/")
        payload = {
            "workspace_id": os.environ["DECISIONVAULT_WORKSPACE_ID"],
            "workspace_token": os.environ["DECISIONVAULT_WORKSPACE_TOKEN"],
            "message": build_message(
                os.environ["CHANGE_TITLE"], os.environ.get("CHANGE_BODY", "")
            ),
            "record_memory": False,
        }
    except KeyError as missing:
        print(f"Missing environment variable: {missing}", file=sys.stderr)
        return 2

    request = urllib.request.Request(
        f"{url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            report = build_report(json.loads(response.read()))
    except urllib.error.URLError as exc:
        print(f"DecisionVault check failed: {exc}", file=sys.stderr)
        return 1
    if report:
        print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
