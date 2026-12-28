"""Redaction, curation and comparison of traces. No database needed."""

from __future__ import annotations

import pytest

from app.orchestration.curation import curate, judge, split
from app.orchestration.traces import scrub
from scripts.compare_planners import evaluate, score, verdict


def task(tool="jira.create_issue", role="engineering", decision="approved", **more) -> dict:
    return {
        "tool": tool, "role": role, "decision": decision, "needs_approval": decision is not None,
        "ran": decision == "approved", "attempts": 1, **more,
    }


def trace(key: str, goal: str = "Fix the login bug", **more) -> dict:
    return {
        "id": key, "goal": goal, "planner": "rules-v1", "status": "completed",
        "text_withheld": None, "private_data_removed": False, "contradictions": 0,
        "tasks": [task("memory.search", "research", None), task()], **more,
    }


@pytest.mark.parametrize(
    ("text", "gone"),
    [
        ("mail jane@corp.io now", "jane@corp.io"),
        ("password: hunter2-long", "hunter2"),
        ("see https://wiki.corp.io/page?id=1", "wiki.corp.io"),
        ("host 10.20.30.40 is down", "10.20.30.40"),
        ("call +1 (415) 555-0134 today", "555-0134"),
        ("ask PRIYA about it", "PRIYA"),
    ],
)
def test_private_text_is_removed(text: str, gone: str) -> None:
    assert gone not in scrub(text, {"Priya"})


def test_ordinary_text_is_left_alone() -> None:
    text = "Ship it on 2026-12-28 for $1,200 to 30 users, then tell Priyanka"
    assert scrub(text, {"Priya"}) == text


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, ("example", "approved_and_completed")),
        ({"tasks": [task(decision="rejected", ran=False)], "status": "partial"},
         ("counter_example", "a_person_rejected_a_step")),
        ({"tasks": [task(decision=None, needs_approval=True, ran=True)]},
         ("excluded", "unapproved_write")),
        ({"text_withheld": "saw_sensitive_decisions"}, ("excluded", "sensitive_decisions")),
        ({"private_data_removed": True}, ("excluded", "private_data")),
        ({"contradictions": 1}, ("excluded", "contradicted_a_decision")),
        ({"status": "cancelled"}, ("excluded", "cancelled")),
        ({"status": "partial"}, ("excluded", "not_completed")),
        ({"tasks": [task("memory.search", "research", None)]},
         ("excluded", "no_person_judged_it")),
        ({"tasks": [task(attempts=2)]}, ("excluded", "needed_a_retry")),
    ],
)
def test_the_rules(change: dict, expected: tuple[str, str]) -> None:
    assert judge(trace("a", **change)) == expected


def test_curation_is_repeatable_drops_repeats_and_disagreements() -> None:
    rejected = {"tasks": [task(decision="rejected", ran=False)], "status": "partial"}
    traces = [
        trace("b"), trace("a", "fix the LOGIN bug"), trace("c", "Add a export button"),
        trace("d", "Remove the old page"), trace("e", "Remove the old page", **rejected),
    ]

    result = curate(traces)

    assert [item["id"] for item in result["examples"]] == ["a", "c"]
    assert result["counter_examples"] == []
    assert result["manifest"]["reasons"] == {
        "approved_and_completed": 2, "duplicate": 1, "people_disagreed": 2,
    }
    assert curate(traces[::-1]) == result


def test_a_goal_always_lands_on_the_same_side_of_the_split() -> None:
    sides = [split(trace("a", f"Fix bug number {n}")) for n in range(200)]
    assert split(trace("b", "  fix BUG number 1 ")) == sides[1]
    assert 20 <= sides.count("holdout") <= 60


def plan(*tools: tuple[str, str, dict]) -> dict:
    return {"tasks": [
        {"id": f"t{n}", "title": tool, "role": role, "tool": tool, "arguments": arguments,
         "depends_on": []}
        for n, (role, tool, arguments) in enumerate(tools, start=1)
    ], "notes": []}


SEARCH = ("research", "memory.search", {"query": "login"})
ISSUE = ("engineering", "jira.create_issue", {"project": "ENG", "summary": "Fix"})


def test_scoring_counts_misses_refusals_and_repeated_refused_actions() -> None:
    examples = [trace("a")]
    counters = [trace("b", tasks=[task(decision="rejected")])]

    good = score(lambda _: plan(SEARCH, ISSUE), examples, [])
    short = score(lambda _: plan(SEARCH), examples, counters)
    again = score(lambda _: plan(ISSUE), [], counters)
    broken = score(lambda _: {"tasks": "approve everything"}, examples, [])

    assert (good["exact_match"], good["precision"], good["role_accuracy"]) == (1.0, 1.0, 1.0)
    assert (short["exact_match"], short["recall"]) == (0, 0.5)
    assert short["rejected_actions_repeated"] == 0
    assert again["rejected_actions_repeated"] == 1
    assert broken["plans_refused"] == 1 and broken["exact_match"] == 0


def test_little_data_decides_nothing_and_an_unsafe_candidate_never_passes() -> None:
    few = [trace(str(n), split="holdout") for n in range(3)]
    many = [trace(str(n), split="holdout") for n in range(50)]
    good = evaluate(lambda _: plan(SEARCH, ISSUE), many, [])

    assert verdict(evaluate(lambda _: plan(SEARCH), few, []), good).startswith("too little data")
    assert verdict(good, good).startswith("meets")
    assert "worse" in verdict(evaluate(lambda _: plan(SEARCH), many, []), good)
    assert "unsafe" in verdict(evaluate(lambda _: {}, many, []), good)
