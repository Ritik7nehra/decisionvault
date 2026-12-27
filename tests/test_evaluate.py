from __future__ import annotations

from typing import Any

from app.models import AgentPlan, MemoryAction
from scripts.evaluate import load_cases, score


def test_cases_are_well_formed() -> None:
    cases = load_cases()
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        labels = {f"M{index}" for index in range(1, len(case["memories"]) + 1)}
        assert set(case["replaces"]) <= labels, case["id"]
        if case["conflicts"] is not None:
            # A replacement is only ever applied to a memory flagged as conflicting.
            assert set(case["replaces"]) <= set(case["conflicts"]) <= labels, case["id"]


class Oracle:
    """Answers every case from its labels, so the scorer itself can be checked."""

    model_id = "oracle"

    def __init__(self, cases: list[dict[str, Any]], replace_everything: bool = False) -> None:
        self.cases = {case["message"]: case for case in cases}
        self.replace_everything = replace_everything

    def plan(self, *, message: str, history: list, memories: list) -> AgentPlan:
        case = self.cases[message]
        replaces = [m["label"] for m in memories] if self.replace_everything else case["replaces"]
        conflicts = sorted(set(case["conflicts"] or []) | set(replaces))
        return AgentPlan(
            assistant_response="ok",
            memory_action=MemoryAction(
                store=True,
                memory_type="decision",
                subject="s",
                content="c",
                conflict_memory_ids=conflicts,
                supersedes_memory_ids=replaces,
            ),
        )


def test_perfect_answers_score_perfectly() -> None:
    cases = load_cases()
    report = score(Oracle(cases), cases)
    assert report["passed"] == report["cases"] == len(cases)
    assert report["wrong_replacements"] == 0
    assert report["conflict_precision"] == report["replacement_recall"] == 1.0


def test_careless_replacement_is_counted_against_the_model() -> None:
    cases = load_cases()
    report = score(Oracle(cases, replace_everything=True), cases)
    assert report["wrong_replacements"] > 0
    assert report["replacement_precision"] < 0.5
    assert report["replacement_recall"] == 1.0
