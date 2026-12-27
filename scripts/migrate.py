#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `app` importable when run as a script

import psycopg  # noqa: E402

from app.config import get_settings  # noqa: E402


def load_statements(embedding_dimension: int) -> list[str]:
    statements: list[str] = []
    for path in sorted((ROOT / "migrations").glob("*.sql")):
        sql = path.read_text(encoding="utf-8").replace(
            "{{EMBEDDING_DIMENSION}}", str(embedding_dimension)
        )
        statements.extend(
            statement.strip()
            for statement in sql.split("-- statement-break")
            if statement.strip()
        )
    return statements


def apply_migrations(conn: psycopg.Connection, embedding_dimension: int) -> None:
    """Run every migration in order. The connection must be in autocommit mode."""
    statements = load_statements(embedding_dimension)
    for index, statement in enumerate(statements, start=1):
        code = " ".join(
            line.strip() for line in statement.splitlines() if not line.startswith("--")
        )
        print(f"[{index}/{len(statements)}] {code.strip()[:90]}...")
        conn.execute(statement)


def main() -> int:
    settings = get_settings()
    if not settings.database_url:
        print("ERROR: DATABASE_URL is not configured.", file=sys.stderr)
        return 2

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

        apply_migrations(conn, settings.embedding_dimension)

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
