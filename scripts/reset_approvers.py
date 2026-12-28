#!/usr/bin/env python3
"""Recover a workspace whose approver keys are all lost or expired. Dry run unless --apply.

Revokes every approver of one workspace, so its owner can set up a new one. Run by the
operator with DATABASE_URL: the web API deliberately offers no way to do this.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `app` importable when run as a script

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.audit import record_event  # noqa: E402
from app.config import get_settings  # noqa: E402


def reset(conn: psycopg.Connection, workspace_id: UUID, *, apply: bool) -> list[str]:
    """Names of the approvers that are (or would be) revoked."""
    with conn.transaction():
        where = "workspace_id = %s AND role = 'approver' AND revoked_at IS NULL"
        if apply:
            rows = conn.execute(
                f"UPDATE workspace_members SET revoked_at = now() WHERE {where} RETURNING name",
                (workspace_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT name FROM workspace_members WHERE {where}", (workspace_id,)
            ).fetchall()
        if apply and rows:
            record_event(conn, workspace_id, "operator", "approvers_reset",
                         details={"count": len(rows)})
    return [row["name"] for row in rows]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=UUID, required=True)
    parser.add_argument("--apply", action="store_true", help="revoke; without it, only list")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.database_url:
        print("ERROR: DATABASE_URL is not configured.", file=sys.stderr)
        return 2
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as conn:
        names = reset(conn, args.workspace, apply=args.apply)
    print("Revoked:" if args.apply else "Would revoke (dry run, add --apply):")
    for name in names or ["(no approvers)"]:
        print(f"- {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
