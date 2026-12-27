#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

BASE_URL = os.getenv("BASE_URL", "http://localhost:8000").rstrip("/")


def request(path: str, payload: dict | None = None) -> dict | list:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if payload is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{exc.code}: {exc.read().decode('utf-8')}") from exc


def main() -> None:
    print(request("/api/health?deep=true"))
    workspace = request("/api/workspaces", {"name": "Automated smoke test"})
    credentials = {
        "workspace_id": workspace["workspace_id"],
        "workspace_token": workspace["workspace_token"],
    }
    first = request(
        "/api/chat",
        {
            **credentials,
            "message": (
                "Decision: We will use OAuth 2.1 with PKCE for authentication. "
                "JWT-only authentication is rejected because revocation is difficult."
            ),
        },
    )
    print("First turn:", first["answer"])
    if first.get("memory_write") is None:
        raise RuntimeError("First turn did not create durable memory")

    second = request(
        "/api/chat",
        {
            **credentials,
            "conversation_id": None,
            "message": "We are switching authentication to JWT-only and removing OAuth.",
        },
    )
    print("Second turn:", second["answer"])
    print("Conflict:", second["conflict_detected"])
    if not second.get("conflict_detected"):
        raise RuntimeError("Fresh-session contradiction was not detected")
    proposal = second.get("memory_write") or {}
    if proposal.get("status") != "proposed":
        raise RuntimeError("Replacement was not held for approval")

    approved = request(
        "/api/memories/resolve",
        {**credentials, "memory_id": proposal["id"], "approve": True},
    )
    if not approved.get("superseded_memory_ids"):
        raise RuntimeError("Approval did not supersede the prior memory")

    memories = request("/api/memories/list", {**credentials, "limit": 20})
    statuses = {memory["status"] for memory in memories}
    if not {"active", "superseded"}.issubset(statuses):
        raise RuntimeError(f"Expected active and superseded memories, found: {statuses}")
    print("Memories:", memories)
    print("Smoke test passed: recall, conflict detection, approval, and supersession verified.")


if __name__ == "__main__":
    main()
