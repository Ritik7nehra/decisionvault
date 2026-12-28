"""Which traces may be used as examples, and which may not.

These rules are a proposal (docs/learning-criteria.md). Nobody has agreed them yet, and nothing
here trains a model.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from typing import Any

CRITERIA_VERSION = "2026-12-28-proposed"
# One goal in five is set aside, chosen by its own text, so it never moves between the two parts.
HOLDOUT_ONE_IN = 5


def _goal(trace: dict[str, Any]) -> str:
    return " ".join((trace["goal"] or "").lower().split())


def split(trace: dict[str, Any]) -> str:
    digest = int(hashlib.sha256(_goal(trace).encode()).hexdigest()[:8], 16)
    return "holdout" if digest % HOLDOUT_ONE_IN == 0 else "dev"


def judge(trace: dict[str, Any]) -> tuple[str, str]:
    """("example" | "counter_example" | "excluded", why). Safety and privacy are checked first."""
    tasks = trace["tasks"]
    if any(t["needs_approval"] and t["ran"] and t["decision"] != "approved" for t in tasks):
        return "excluded", "unapproved_write"
    if trace["text_withheld"]:
        return "excluded", "sensitive_decisions"
    if trace["private_data_removed"]:
        return "excluded", "private_data"
    if trace["contradictions"]:
        return "excluded", "contradicted_a_decision"
    if trace["status"] == "cancelled":
        return "excluded", "cancelled"
    if any(t["decision"] == "rejected" for t in tasks):
        return "counter_example", "a_person_rejected_a_step"
    if trace["status"] != "completed":
        return "excluded", "not_completed"
    if not any(t["decision"] == "approved" for t in tasks):
        return "excluded", "no_person_judged_it"
    if any(t["attempts"] > 1 for t in tasks):
        return "excluded", "needed_a_retry"
    return "example", "approved_and_completed"


def curate(traces: list[dict[str, Any]]) -> dict[str, Any]:
    """The same traces give the same result, in the same order."""
    reasons: Counter = Counter()
    judged = []
    seen = set()
    for trace in sorted(traces, key=lambda item: item["id"]):
        verdict, reason = judge(trace)
        if verdict != "excluded":
            same = (
                _goal(trace), verdict,
                tuple((t["tool"], t["decision"]) for t in trace["tasks"]),
            )
            if same in seen:
                verdict, reason = "excluded", "duplicate"
            seen.add(same)
        judged.append((trace, verdict, reason))

    # One person approved what another turned down: neither is a safe lesson.
    approved = {_goal(t) for t, verdict, _ in judged if verdict == "example"}
    refused = {_goal(t) for t, verdict, _ in judged if verdict == "counter_example"}
    kept: dict[str, list] = {"example": [], "counter_example": []}
    for trace, verdict, reason in judged:
        if verdict != "excluded" and _goal(trace) in approved & refused:
            verdict, reason = "excluded", "people_disagreed"
        reasons[reason] += 1
        if verdict != "excluded":
            kept[verdict].append({**trace, "split": split(trace)})

    return {
        "examples": kept["example"],
        "counter_examples": kept["counter_example"],
        "manifest": {
            "criteria": CRITERIA_VERSION,
            "traces": len(traces),
            "examples": len(kept["example"]),
            "counter_examples": len(kept["counter_example"]),
            "holdout_examples": sum(t["split"] == "holdout" for t in kept["example"]),
            "reasons": dict(sorted(reasons.items())),
            "written_by": dict(sorted(Counter(t["planner"] for t in traces).items())),
        },
    }
