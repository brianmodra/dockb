"""The cap on what one MCP answer holds."""

import json
from collections.abc import Iterator
from typing import Any

from dockb.services.response_limit import MAX_RESPONSE_CHARS, leading_items_that_fit


def _paragraph(sentence_count: int, sentence_chars: int, **extra: Any) -> dict[str, Any]:
    sentences = [{"id": f"s{index}", "index": index, "text": "é" * sentence_chars} for index in range(sentence_count)]
    return {"id": "p1", "sentences": sentences, **extra}


def _size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def test_paragraphs_within_the_cap_are_answered_unchanged() -> None:
    paragraphs = [_paragraph(2, 10), _paragraph(1, 10)]

    assert leading_items_that_fit(paragraphs, {"title": "Opening"}) == paragraphs


def test_the_rest_of_the_answer_counts_towards_the_cap() -> None:
    paragraphs = [_paragraph(1, 1000) for _ in range(100)]

    alone = leading_items_that_fit(paragraphs, {})
    beside_a_long_title = leading_items_that_fit(paragraphs, {"title": "x" * 10_000})

    assert len(beside_a_long_title) < len(alone) < 100
    assert _size({"title": "x" * 10_000, "paragraphs": beside_a_long_title}) <= MAX_RESPONSE_CHARS


def test_a_paragraph_too_long_for_one_answer_keeps_the_sentences_that_fit() -> None:
    marks = {"matched_sentence_ids": ["s0", "s99"], "matched_sentence_indexes": [0, 99]}

    [shortened] = leading_items_that_fit([_paragraph(100, 1000, **marks), _paragraph(1, 10)], {})

    kept = len(shortened["sentences"])
    assert 0 < kept < 100
    assert [sentence["index"] for sentence in shortened["sentences"]] == list(range(kept))
    assert shortened["sentences_omitted"] == 100 - kept
    assert shortened["matched_sentence_ids"] == ["s0"]
    assert shortened["matched_sentence_indexes"] == [0]
    assert _size({"paragraphs": [shortened]}) <= MAX_RESPONSE_CHARS


def test_a_sentence_too_long_for_one_answer_is_left_out() -> None:
    [shortened] = leading_items_that_fit([_paragraph(1, MAX_RESPONSE_CHARS)], {})

    assert shortened["sentences"] == []
    assert shortened["sentences_omitted"] == 1


def test_a_long_paragraph_after_others_waits_for_the_next_answer() -> None:
    short = _paragraph(1, 10)

    assert leading_items_that_fit([short, _paragraph(100, 1000)], {}) == [short]


def _characters(count: int) -> list[dict[str, str]]:
    return [{"id": f"k{index}", "title": "x" * 100} for index in range(count)]


def test_an_item_loses_the_end_of_its_longest_list_and_keeps_the_others() -> None:
    [shortened] = leading_items_that_fit([{"mentions": _characters(1000), "speakers": _characters(20)}], {})

    kept = len(shortened["mentions"])
    assert 0 < kept < 1000
    assert shortened["mentions"] == _characters(kept)
    assert shortened["mentions_omitted"] == 1000 - kept
    assert shortened["speakers"] == _characters(20)
    assert "speakers_omitted" not in shortened
    assert _size({"items": [shortened]}) <= MAX_RESPONSE_CHARS


def test_an_item_with_two_lists_too_long_loses_the_end_of_both() -> None:
    [shortened] = leading_items_that_fit([{"mentions": _characters(1000), "speakers": _characters(900)}], {})

    assert shortened["mentions_omitted"] == 1000
    assert 0 < len(shortened["speakers"]) < 900
    assert shortened["speakers_omitted"] == 900 - len(shortened["speakers"])
    assert _size({"items": [shortened]}) <= MAX_RESPONSE_CHARS


def test_items_after_a_full_answer_are_not_built() -> None:
    built = 0

    def items() -> Iterator[dict[str, Any]]:
        nonlocal built
        for _ in range(100):
            built += 1
            yield _paragraph(1, 10_000)

    fitting = leading_items_that_fit(items(), {})

    assert built == len(fitting) + 1 < 100


def test_an_item_with_a_text_too_long_loses_the_end_of_it() -> None:
    [shortened] = leading_items_that_fit([{"role": "é" * MAX_RESPONSE_CHARS, "occupation": "Sergeant"}], {})

    kept = len(shortened["role"])
    assert 0 < kept < MAX_RESPONSE_CHARS
    assert shortened["role_omitted"] == MAX_RESPONSE_CHARS - kept
    assert shortened["occupation"] == "Sergeant"
    assert _size({"items": [shortened]}) <= MAX_RESPONSE_CHARS
