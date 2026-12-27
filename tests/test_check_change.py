from __future__ import annotations

from scripts.check_change import MAX_CHARS, build_message, build_report


def test_report_lists_only_the_conflicting_decisions() -> None:
    report = build_report(
        {
            "conflicting_memory_ids": ["a"],
            "retrieved_memories": [
                {"id": "a", "subject": "auth", "content": "Use OAuth. Ask @octocat <b>"},
                {"id": "b", "subject": "database", "content": "Use PostgreSQL."},
            ],
        }
    )

    assert "Use OAuth" in report
    assert "PostgreSQL" not in report
    assert "@octocat" not in report  # no one gets notified by recorded text
    assert "<b>" not in report


def test_no_conflict_gives_no_report() -> None:
    assert build_report({"conflicting_memory_ids": [], "retrieved_memories": []}) == ""


def test_long_descriptions_are_cut_to_the_server_limit() -> None:
    assert len(build_message("title", "x" * 20_000)) == MAX_CHARS
