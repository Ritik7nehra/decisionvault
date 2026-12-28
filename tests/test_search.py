from app.search import any_word_query, is_lookup, merge, plain_words


def row(key: str, similarity: float = 0.5) -> dict:
    return {"id": key, "similarity": similarity}


def test_punctuation_never_reaches_the_query_parser() -> None:
    assert plain_words("what's our ADR-014 rule & (queue)! | 'x'?") == (
        "what s our adr 014 rule queue x"
    )
    assert plain_words("??? --- !!!") == ""


def test_only_a_few_words_count_as_a_lookup() -> None:
    assert is_lookup("PKCE")
    assert is_lookup("secrets-manager rotation")
    assert not is_lookup("how do people log in")
    assert not is_lookup("?!")


def test_any_word_query_joins_the_database_stems() -> None:
    assert any_word_query("'log':3 'user':1") == "'log' | 'user'"
    assert any_word_query("") == ""


def test_a_record_found_both_ways_beats_one_found_once() -> None:
    merged = merge([row("a"), row("b")], [row("b"), row("c")], limit=3)

    assert [item["id"] for item in merged] == ["b", "a", "c"]
    assert merged[0]["matched_by"] == ["meaning", "words"]
    assert merged[1]["matched_by"] == ["meaning"]
    assert merged[2]["matched_by"] == ["words"]


def test_with_no_word_matches_the_meaning_order_is_kept() -> None:
    merged = merge([row("a", 0.9), row("b", 0.8), row("c", 0.7)], [], limit=2)

    assert [item["id"] for item in merged] == ["a", "b"]


def test_equal_scores_fall_back_to_similarity() -> None:
    merged = merge([row("a", 0.2)], [row("b", 0.6)], limit=2)

    assert [item["id"] for item in merged] == ["b", "a"]
