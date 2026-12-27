#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg

from app.config import get_settings


def main() -> int:
    settings = get_settings()
    if not settings.database_url:
        print("ERROR: DATABASE_URL is not configured.", file=sys.stderr)
        return 2

    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "001_init.sql"
    sql = migration_path.read_text(encoding="utf-8").replace(
        "{{EMBEDDING_DIMENSION}}", str(settings.embedding_dimension)
    )
    statements = [
        statement.strip()
        for statement in sql.split("-- statement-break")
        if statement.strip()
    ]

    try_enable = os.getenv("TRY_ENABLE_VECTOR_INDEX", "true").lower() in {"1", "true", "yes"}
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        if try_enable:
            try:
                conn.execute("SET CLUSTER SETTING feature.vector_index.enabled = true")
                print("Vector indexes enabled (or already enabled).")
            except Exception as exc:
                print(
                    "Could not change the cluster setting; continuing because CockroachDB Cloud "
                    f"may already have vector indexing enabled. ({exc.__class__.__name__})"
                )

        for index, statement in enumerate(statements, start=1):
            preview = " ".join(statement.split())[:90]
            print(f"[{index}/{len(statements)}] {preview}...")
            conn.execute(statement)

        rows = conn.execute(
            """
            SELECT DISTINCT index_name
            FROM [SHOW INDEXES FROM memories]
            ORDER BY index_name
            """
        ).fetchall()
        print("\nMemory indexes:")
        for row in rows:
            print(f"- {row[0]}")

    print("\nMigration complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
