#!/usr/bin/env python3
"""Delete old operational records. Dry run unless --apply.

Run by the operator with a DATABASE_URL that may DELETE; the application's own database user
may not. Recorded decisions are never deleted: they are what the product is for.

    python scripts/purge_retention.py --runs-days 90 --audit-days 365 --chat-days 90
    python scripts/purge_retention.py --runs-days 90 --apply
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `app` importable when run as a script

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.audit import record_event  # noqa: E402
from app.config import get_settings  # noqa: E402

BATCH = 500


@dataclass(frozen=True)
class Rule:
    name: str
    table: str
    where: str  # takes one parameter: the age in days
    days: int
    clear: str = ""  # columns to empty instead of deleting the row


def rules(
    runs_days: int | None, audit_days: int | None, chat_days: int | None,
    revoked_days: int | None,
) -> list[Rule]:
    older = "< now() - %s::INT * INTERVAL '1 day'"
    # Leftovers of sign-in are useless a day after they expire, so these always go.
    found = [
        Rule("expired sign-in attempts", "sign_in_requests", f"expires_at {older}", 1),
        Rule("expired sessions", "member_sessions", f"expires_at {older}", 1),
    ]
    if runs_days is not None:
        # Finished runs only. Their tasks, approvals and tool calls go with them.
        found.append(Rule(
            "finished runs", "orchestration_runs",
            f"status IN ('completed', 'partial', 'cancelled') AND updated_at {older}", runs_days,
        ))
    if chat_days is not None:
        # Conversations with nothing newer than the cutoff, with their messages and traces.
        found.append(Rule(
            "old conversations", "conversations",
            f"""created_at {older} AND NOT EXISTS (
                SELECT 1 FROM messages WHERE messages.conversation_id = conversations.id
                AND messages.created_at >= now() - {int(chat_days)} * INTERVAL '1 day'
            )""", chat_days,
        ))
    if revoked_days is not None:
        found.append(Rule(
            "emails of revoked members", "workspace_members",
            f"email IS NOT NULL AND revoked_at {older}", revoked_days,
            clear="email = NULL, identity_subject = NULL",
        ))
    if audit_days is not None:
        found.append(Rule("audit events", "audit_events", f"created_at {older}", audit_days))
    return found


def purge(conn: psycopg.Connection, chosen: list[Rule], *, apply: bool) -> dict[str, int]:
    """Count, or remove in small batches. The connection must be in autocommit mode."""
    totals: dict[str, int] = {}
    by_workspace: dict[str, Counter] = {}
    for rule in chosen:
        if not apply:
            row = conn.execute(
                f"SELECT count(*) AS n FROM {rule.table} WHERE {rule.where}", (rule.days,)
            ).fetchone()
            totals[rule.name] = row["n"]
            continue
        if rule.clear:
            verb = f"UPDATE {rule.table} SET {rule.clear}"
        else:
            verb = f"DELETE FROM {rule.table}"
        totals[rule.name] = 0
        while True:
            rows = conn.execute(
                f"{verb} WHERE {rule.where} LIMIT {BATCH} RETURNING workspace_id", (rule.days,)
            ).fetchall()
            totals[rule.name] += len(rows)
            for row in rows:
                by_workspace.setdefault(str(row["workspace_id"]), Counter())[rule.name] += 1
            if len(rows) < BATCH:
                break
    for workspace_id, counts in by_workspace.items():
        with conn.transaction():
            record_event(conn, workspace_id, "operator", "retention_purge",
                         details={"removed": dict(counts)})
    return totals


def _days(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1 day")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs-days", type=_days, help="finished runs older than this")
    parser.add_argument("--audit-days", type=_days, help="audit events older than this")
    parser.add_argument("--chat-days", type=_days, help="conversations idle longer than this")
    parser.add_argument("--revoked-days", type=_days, help="emails of members revoked this long")
    parser.add_argument("--apply", action="store_true", help="delete; without it, only count")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.database_url:
        print("ERROR: DATABASE_URL is not configured.", file=sys.stderr)
        return 2
    chosen = rules(args.runs_days, args.audit_days, args.chat_days, args.revoked_days)
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as conn:
        totals = purge(conn, chosen, apply=args.apply)
    print("Removed:" if args.apply else "Would remove (dry run, add --apply):")
    for name, count in totals.items():
        print(f"- {name}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
