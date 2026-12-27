#!/usr/bin/env python3
"""Score contradiction detection on the labelled cases in evals/.

This measures the planning step only: each case hands the model its memories directly, so
retrieval quality is not included. `--mode bedrock` makes one paid model call per case.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # make `app` importable when run as a script

from app.agent import DecisionAgent  # noqa: E402
from app.ai import AIService, BedrockAIService, DeterministicAIService  # noqa: E402
from app.config import get_settings  # noqa: E402

CASES = ROOT / "evals" / "contradiction_cases.jsonl"


def load_cases(path: Path = CASES) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def predict(service: AIService, case: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Return the labels the planner flags as conflicting and the labels it would replace."""
    memories = [
        {
            "id": uuid5(NAMESPACE_URL, f"{case['id']}/M{index}"),
            "label": f"M{index}",
            "memory_type": "decision",
            "subject": subject,
            "content": content,
            "stance": "adopt",
            "status": "active",
            "similarity": 0.8,
        }
        for index, (subject, content) in enumerate(case["memories"], start=1)
    ]
    labels = {str(memory["id"]): memory["label"] for memory in memories}
    raw = service.plan(message=case["message"], history=[], memories=memories)
    # The same filtering the live agent applies before it writes anything.
    action = DecisionAgent._normalize_plan(raw, memories, case["message"]).memory_action
    return (
        {labels[value] for value in action.conflict_memory_ids},
        {labels[value] for value in action.supersedes_memory_ids},
    )


def ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def score(service: AIService, cases: Iterable[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, int] = defaultdict(int)
    categories: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    failures: list[dict[str, Any]] = []

    for case in cases:
        try:
            conflicts, replaces = predict(service, case)
        except Exception as exc:  # a failed call counts against the model, not the run
            counts["errors"] += 1
            categories[case["category"]][1] += 1
            failures.append({"id": case["id"], "error": exc.__class__.__name__})
            continue

        expected_replaces = set(case["replaces"])
        correct = replaces == expected_replaces
        counts["replace_hit"] += len(replaces & expected_replaces)
        counts["replace_predicted"] += len(replaces)
        counts["replace_expected"] += len(expected_replaces)
        counts["wrong_replacements"] += len(replaces - expected_replaces)

        if case["conflicts"] is not None:  # null means either answer is reasonable
            expected_conflicts = set(case["conflicts"])
            correct = correct and conflicts == expected_conflicts
            counts["conflict_hit"] += len(conflicts & expected_conflicts)
            counts["conflict_predicted"] += len(conflicts)
            counts["conflict_expected"] += len(expected_conflicts)

        categories[case["category"]][0] += int(correct)
        categories[case["category"]][1] += 1
        counts["passed"] += int(correct)
        if not correct:
            failures.append(
                {"id": case["id"], "conflicts": sorted(conflicts), "replaces": sorted(replaces)}
            )

    total = sum(seen for _, seen in categories.values())
    return {
        "model": service.model_id,
        "cases": total,
        "passed": counts["passed"],
        "errors": counts["errors"],
        "conflict_precision": ratio(counts["conflict_hit"], counts["conflict_predicted"]),
        "conflict_recall": ratio(counts["conflict_hit"], counts["conflict_expected"]),
        "replacement_precision": ratio(counts["replace_hit"], counts["replace_predicted"]),
        "replacement_recall": ratio(counts["replace_hit"], counts["replace_expected"]),
        "wrong_replacements": counts["wrong_replacements"],
        "by_category": {name: f"{ok}/{seen}" for name, (ok, seen) in sorted(categories.items())},
        "failures": failures,
    }


def build_service(mode: str) -> AIService:
    settings = get_settings()
    if mode == "deterministic":
        return DeterministicAIService(settings.embedding_dimension)
    return BedrockAIService(
        region=settings.aws_region,
        model_id=settings.bedrock_chat_model_id,
        embedding_model_id=settings.bedrock_embedding_model_id,
        embedding_dimension=settings.embedding_dimension,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", choices=("deterministic", "bedrock"), default="deterministic")
    parser.add_argument("--output", type=Path, help="also write the report to this JSON file")
    parser.add_argument("--cases", type=Path, default=CASES, help="another labelled case file")
    args = parser.parse_args()

    report = score(build_service(args.mode), load_cases(args.cases))
    text = json.dumps(report, indent=2)
    print(text)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
