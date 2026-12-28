"""A finished run as a record fit to study later: its shape is kept, private text is removed.

Only workspaces the operator names are read, and nothing is sent anywhere. Removal is by pattern,
by field and by known name. It cannot recognise the name of a stranger or a company in free text,
so read an export before giving it to anyone.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from psycopg import Connection

from app.audit import record_event
from app.classes import allowed, highest
from app.orchestration.redact import redact
from app.orchestration.states import FINISHED_RUN

SCHEMA = "decisionvault.trace/1"
# Fields that name a person, customer or supplier: dropped, and removed from all other text.
NAME_FIELDS = frozenset({"to", "account", "vendor"})
# Dropped, but not searched for elsewhere: it is free text that usually repeats the goal.
DROPPED_FIELDS = NAME_FIELDS | {"value"}
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE), "[url]"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[ip]"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
                re.IGNORECASE), "[id]"),
)
# Ten or more digits, however spaced: telephone and account numbers. Dates have eight.
_NUMBER = re.compile(r"(?<![\w-])\+?\(?\d[\d ().-]{8,}\d(?![\w-])")


def scrub(text: str, names: Iterable[str] = ()) -> str:
    text = redact(text)  # secrets and email addresses
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    text = _NUMBER.sub(
        lambda found: "[number]" if sum(map(str.isdigit, found[0])) >= 10 else found[0], text
    )
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "[name]", text, flags=re.IGNORECASE)
    return text


def _pseudonym(kind: str, value: UUID, length: int) -> str:
    return hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()[:length]


def _role(actor: str) -> str:
    """Who did it, without their name."""
    return actor if actor.startswith("agent:") else actor.split(":", 1)[0]


def build_trace(
    run: dict[str, Any],
    *,
    decisions: dict[UUID, str],
    names: set[str],
    classes: dict[str, str],
) -> dict[str, Any]:
    """`decisions` is what people said per task; `classes` is each memory's class today."""
    tasks = [task for task in run["tasks"] if task["plan_version"] == run["plan_version"]]
    conflicts = run["notes"].get("conflicts", [])
    seen = [item.get("data_class", "internal") for item in conflicts]
    for task in tasks:
        if task["tool"] == "memory.search":
            for found in (task["result"] or {}).get("decisions", []):
                seen.append(found.get("data_class", "internal"))
                seen.append(classes.get(found["id"], "internal"))
    top = highest(seen)

    withheld = None
    if not allowed(top, "internal"):
        withheld = "saw_sensitive_decisions"
    elif run["planner"].startswith("model:") and any(
        not allowed(value, "internal") for value in classes.values()
    ):
        # A model plan may quote a decision it was shown, and which ones is not recorded.
        withheld = "model_plan_where_sensitive_decisions_exist"

    known = set(names)
    for task in run["tasks"]:
        for field in NAME_FIELDS & task["arguments"].keys():
            value = task["arguments"][field]
            known.update(value if isinstance(value, list) else [value])
    known = {name for name in known if len(name) >= 2 and name != "not named"}

    removed = False

    def clean(value: Any) -> Any:
        nonlocal removed
        if not isinstance(value, str):
            return value
        cleaned = scrub(value, known)
        removed |= cleaned != value or "[redacted" in value
        return cleaned

    def arguments(task: dict[str, Any]) -> dict[str, Any]:
        nonlocal removed
        kept = {}
        for field, value in task["arguments"].items():
            if field in DROPPED_FIELDS:
                removed = True
                kept[field] = "[removed]"
            else:
                kept[field] = clean(value)
        return kept

    started = {
        event["step"] for event in run["audit"] if event["event"] == "tool_call_started"
    }
    first = run["audit"][0]["created_at"] if run["audit"] else run["created_at"]
    traced = [
        {
            "step": task["step"],
            "role": task["role"],
            "tool": task["tool"],
            "depends_on": task["depends_on"],
            "status": task["status"],
            "needs_approval": task["needs_approval"],
            "ran": task["step"] in started,
            "decision": decisions.get(task["id"]),
            "attempts": task["attempts"],
            "error": scrub(task["error"], known) if task["error"] else None,
            "arguments": None if withheld else arguments(task),
        }
        for task in tasks
    ]
    return {
        "schema": SCHEMA,
        "id": _pseudonym("trace", run["id"], 16),
        "workspace": _pseudonym("workspace", run["workspace_id"], 12),
        "planner": run["planner"],
        "status": run["status"],
        "revised": run["plan_version"] > 1,
        "goal": None if withheld else clean(run["goal"]),
        "text_withheld": withheld,
        "private_data_removed": removed,
        "highest_class_seen": top,
        "contradictions": len(conflicts),
        "tasks": traced,
        # What happened and when, without the details, which can hold anything.
        "events": [
            {
                "after_ms": int((event["created_at"] - first).total_seconds() * 1000),
                "event": event["event"],
                "by": _role(event["actor"]),
                "step": event["step"],
            }
            for event in run["audit"]
        ],
        "usage": {
            key: run[key]
            for key in ("input_tokens", "output_tokens", "embedding_tokens", "planning_ms")
        },
    }


def export(conn: Connection[Any], workspace_ids: Iterable[UUID]) -> list[dict[str, Any]]:
    """Traces of the finished runs of these workspaces. The connection returns rows as dicts."""
    traces = []
    for workspace_id in dict.fromkeys(workspace_ids):
        workspace = conn.execute(
            "SELECT name FROM workspaces WHERE id = %s", (workspace_id,)
        ).fetchone()
        if workspace is None:
            raise LookupError(f"No workspace {workspace_id}")
        names = {workspace["name"]} | {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM workspace_members WHERE workspace_id = %s", (workspace_id,)
            )
        }
        classes = {
            str(row["id"]): row["data_class"]
            for row in conn.execute(
                "SELECT id, data_class FROM memories WHERE workspace_id = %s", (workspace_id,)
            )
        }
        runs = conn.execute(
            "SELECT * FROM orchestration_runs WHERE workspace_id = %s AND status = ANY(%s)",
            (workspace_id, list(FINISHED_RUN)),
        ).fetchall()
        for run in runs:
            run["tasks"] = conn.execute(
                """
                SELECT * FROM orchestration_tasks WHERE run_id = %s
                ORDER BY plan_version, position
                """,
                (run["id"],),
            ).fetchall()
            run["audit"] = conn.execute(
                """
                SELECT actor, event, step, created_at FROM audit_events
                WHERE workspace_id = %s AND run_id = %s ORDER BY created_at, id
                """,
                (workspace_id, run["id"]),
            ).fetchall()
            decisions = {
                row["task_id"]: row["decision"]  # the last word on each task
                for row in conn.execute(
                    """
                    SELECT a.task_id, a.decision FROM orchestration_approvals AS a
                    JOIN orchestration_tasks AS t ON t.id = a.task_id
                    WHERE t.run_id = %s ORDER BY a.created_at
                    """,
                    (run["id"],),
                )
            }
            traces.append(build_trace(run, decisions=decisions, names=names, classes=classes))
        record_event(conn, workspace_id, "operator", "traces_exported",
                     details={"runs": len(runs)})
    return sorted(traces, key=lambda trace: trace["id"])
