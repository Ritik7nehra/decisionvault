"""Find records by meaning (vector distance) and by words (full-text), then merge the two."""

from __future__ import annotations

import re
from typing import Any

# How much each list is asked for before merging, and the usual reciprocal-rank constant.
CANDIDATES = 20
RRF_K = 60
MAX_WORDS = 40
# Up to this many words is a lookup ("PKCE", "secrets manager"), where matching words helps. A
# longer question ranks by meaning alone: its everyday words pushed right answers down when
# mixed in (see evals/retrieval).
LOOKUP_WORDS = 3


def plain_words(text: str) -> str:
    """Keep only letters and digits, so user text is never read as search syntax."""
    return " ".join(re.findall(r"[^\W_]+", text.lower()))


def is_lookup(text: str) -> bool:
    return 0 < len(plain_words(text).split()) <= LOOKUP_WORDS


def any_word_query(tsvector_text: str) -> str:
    """Turn "'log':3 'user':1" into a query that matches any of those words.

    The database has already removed filler words and reduced the rest to stems.
    """
    words = re.findall(r"'([^']+)'", tsvector_text)[:MAX_WORDS]
    return " | ".join(f"'{word}'" for word in words)


def merge(
    by_meaning: list[dict[str, Any]],
    by_words: list[dict[str, Any]],
    limit: int,
) -> list[dict[str, Any]]:
    """Reciprocal rank fusion: a record scores by its place in each list, not by raw numbers.

    Each result gets `matched_by`, naming the lists that found it.
    """
    scores: dict[Any, float] = {}
    found: dict[Any, dict[str, Any]] = {}
    for source, rows in (("meaning", by_meaning), ("words", by_words)):
        for place, row in enumerate(rows, start=1):
            key = row["id"]
            record = found.setdefault(key, {**row, "matched_by": []})
            record["matched_by"].append(source)
            scores[key] = scores.get(key, 0.0) + 1 / (RRF_K + place)
    ordered = sorted(found, key=lambda key: (-scores[key], -float(found[key]["similarity"])))
    return [found[key] for key in ordered[:limit]]
