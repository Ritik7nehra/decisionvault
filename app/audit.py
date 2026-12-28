"""Append to the audit trail, inside the transaction that makes the change being recorded."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.types.json import Jsonb

from app.orchestration.redact import redact


def record_event(
    conn: Connection[Any],
    workspace_id: UUID,
    actor: str,
    event: str,
    *,
    run_id: UUID | None = None,
    step: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (workspace_id, run_id, step, actor, event, details)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (workspace_id, run_id, step, actor[:120], event, Jsonb(redact(details or {}))),
    )
