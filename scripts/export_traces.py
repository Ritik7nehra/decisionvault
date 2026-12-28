#!/usr/bin/env python3
"""Write the finished runs of chosen workspaces to a local file, with private text removed.

Run by the operator, only for workspaces whose owners agree. Nothing is sent anywhere.

    python scripts/export_traces.py --workspace <id> --out traces/traces.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `app` importable when run as a script

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.orchestration.traces import export  # noqa: E402


def write_lines(path: Path, records: list[dict]) -> None:
    """One JSON object to a line, readable by this user only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        for record in records:
            out.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=UUID, action="append", required=True,
                        help="a workspace to export; repeat for more. There is no 'all'.")
    parser.add_argument("--out", type=Path, default=Path("traces/traces.jsonl"))
    args = parser.parse_args()

    settings = get_settings()
    if not settings.database_url:
        print("ERROR: DATABASE_URL is not configured.", file=sys.stderr)
        return 2
    with psycopg.connect(settings.database_url, autocommit=True, row_factory=dict_row) as conn:
        try:
            traces = export(conn, args.workspace)
        except LookupError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    write_lines(args.out, traces)
    print(f"Wrote {len(traces)} finished run(s) to {args.out}. Read it before sharing it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
