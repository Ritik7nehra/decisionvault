#!/usr/bin/env python3
"""Score how often search puts the right decision first: by meaning, by words, and both.

Needs a migrated database in DATABASE_URL. Meaning vectors come from one of:
  --embedder offline            built-in hashed words; checks the machinery, says nothing about AI
  --embedder bedrock            Amazon Titan (needs AWS credentials; costs under one cent)
  --embedder recorded:FILE      meaning rankings saved by an earlier Titan run
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `app` importable when run as a script

from app.ai import BedrockAIService, DeterministicAIService  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.search import CANDIDATES, is_lookup, merge  # noqa: E402

DATA = ROOT / "evals" / "retrieval"


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def place_of(expected: str, ranked: list[str]) -> int | None:
    """1 for first place; None when the right record was not returned."""
    return ranked.index(expected) + 1 if expected in ranked else None


def scores(places: list[int | None]) -> dict[str, float | int]:
    total = len(places)
    return {
        "queries": total,
        "first": round(sum(place == 1 for place in places) / total, 3),
        "top5": round(sum(place is not None and place <= 5 for place in places) / total, 3),
        "mrr": round(sum(1 / place for place in places if place) / total, 3),
    }


def load(database: Database, decisions: list[dict], embed) -> tuple:
    """Put the sample decisions into a new workspace and remember which row is which."""
    workspace = database.create_workspace("retrieval evaluation")
    names = {}
    with database._get_pool().connection() as conn:
        for decision in decisions:
            row_id = uuid4()
            names[row_id] = decision["id"]
            conn.execute(
                f"""
                INSERT INTO memories
                    (id, workspace_id, memory_type, subject, content, embedding)
                VALUES (%s, %s, 'decision', %s, %s,
                        %s::VECTOR({database.embedding_dimension}))
                """,
                (
                    row_id,
                    workspace["id"],
                    decision["subject"],
                    decision["content"],
                    database._vector_literal(embed(decision["content"])),
                ),
            )
            conn.commit()  # one row per transaction, so creation times keep file order
    return workspace["id"], workspace["workspace_token"], names


def evaluate(database: Database, embed, recorded: dict | None) -> tuple[dict, dict]:
    decisions = read_jsonl(DATA / "decisions.jsonl")
    queries = read_jsonl(DATA / "queries.jsonl")
    workspace_id, token, names = load(database, decisions, embed)
    places: dict[str, list[tuple[dict, int | None]]] = {}
    rankings: dict[str, list] = {}
    try:
        for query in queries:
            by_meaning, by_words = database.search_candidates(
                workspace_id, token, embed(query["query"]), query["query"]
            )
            for row in by_meaning + by_words:
                row["id"] = names[row["id"]]
            if recorded is not None:
                by_meaning = [
                    {"id": name, "similarity": similarity}
                    for name, similarity in recorded[query["id"]]
                ]
                known = dict(recorded[query["id"]])
                for row in by_words:
                    row["similarity"] = known.get(row["id"], 0.0)
            rankings[query["id"]] = [
                [row["id"], round(float(row["similarity"]), 4)] for row in by_meaning
            ]
            lookup = by_words if is_lookup(query["query"]) else []
            methods = {
                "meaning only": by_meaning,
                "words only": by_words,
                "always mixed": merge(by_meaning, by_words, CANDIDATES),
                "app: mixed for lookups": merge(by_meaning, lookup, CANDIDATES),
            }
            methods = {name: [row["id"] for row in rows] for name, rows in methods.items()}
            for method, ranked in methods.items():
                places.setdefault(method, []).append(
                    (query, place_of(query["expected"], ranked))
                )
    finally:
        with database._get_pool().connection() as conn:
            conn.execute("DELETE FROM workspaces WHERE id = %s", (workspace_id,))

    report = {}
    for method, results in places.items():
        report[method] = {
            group: scores([place for query, place in results if keep(query)])
            for group, keep in {
                "dev": lambda query: query["split"] == "dev",
                "test": lambda query: query["split"] == "test",
                "term": lambda query: query["kind"] == "term",
                "question": lambda query: query["kind"] == "question",
                "paraphrase": lambda query: query["kind"] == "paraphrase",
            }.items()
        }
    return report, rankings


def table(report: dict) -> str:
    lines = [f"{'method':<28}{'split':<6}{'first':>7}{'top 5':>7}{'MRR':>7}"]
    for split in ("dev", "test"):
        for method, groups in report.items():
            row = groups[split]
            lines.append(
                f"{method:<28}{split:<6}{row['first']:>7.0%}{row['top5']:>7.0%}{row['mrr']:>7.3f}"
            )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embedder", default="offline")
    parser.add_argument("--record", type=Path, help="save the meaning rankings to this file")
    parser.add_argument("--out", type=Path, help="save the scores to this file")
    args = parser.parse_args()

    settings = get_settings()
    if not settings.database_url:
        print("ERROR: DATABASE_URL is not configured.", file=sys.stderr)
        return 2
    offline = DeterministicAIService(settings.embedding_dimension)
    recorded = None
    if args.embedder == "bedrock":
        service = BedrockAIService(
            region=settings.aws_region,
            model_id=settings.bedrock_chat_model_id,
            embedding_model_id=settings.bedrock_embedding_model_id,
            embedding_dimension=settings.embedding_dimension,
        )
        embed, model = service.embed, settings.bedrock_embedding_model_id
    elif args.embedder.startswith("recorded:"):
        saved = json.loads(Path(args.embedder.split(":", 1)[1]).read_text(encoding="utf-8"))
        recorded, model = saved["rankings"], saved["model"]
        embed = offline.embed  # placeholder vectors; the saved rankings replace their order
    elif args.embedder == "offline":
        embed, model = offline.embed, offline.embedding_model_id
    else:
        parser.error("--embedder must be offline, bedrock or recorded:FILE")

    database = Database(settings.database_url, settings.embedding_dimension)
    try:
        report, rankings = evaluate(database, embed, recorded)
    finally:
        database.close()

    print(f"Meaning vectors: {model}\n")
    print(table(report))
    if args.record:
        args.record.write_text(
            json.dumps({"model": model, "rankings": rankings}, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    if args.out:
        args.out.write_text(
            json.dumps({"model": model, "scores": report}, indent=2) + "\n", encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
