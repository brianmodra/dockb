"""The shape that the MCP tools' answers share."""

import json
from typing import Any

from dockb.services.mcp_answers import chapter_reference, character_reference, paged_answer, paragraph_reference
from dockb.services.response_limit import MAX_RESPONSE_CHARS


def _result(number: int, sentence_chars: int = 10) -> dict[str, Any]:
    return {"paragraph": {"id": f"p{number}", "index": number}, "sentences": [{"id": "s", "index": 0, "text": "é" * sentence_chars}]}


def test_references_name_their_parts() -> None:
    assert chapter_reference("c7", "Opening 7", 6) == {"id": "c7", "title": "Opening 7", "index": 6}
    assert character_reference("k1", "Karakas") == {"id": "k1", "title": "Karakas"}
    assert paragraph_reference("p31", 30) == {"id": "p31", "index": 30}


def test_results_that_fit_are_answered_whole_with_nothing_left() -> None:
    results = [_result(0), _result(1)]

    assert paged_answer(results, 0, dict) == {"items": results, "total": 2, "next_offset": None}


def test_items_are_built_from_the_results_that_are_answered() -> None:
    assert paged_answer([1, 2, 3], 1, lambda number: {"double": number * 2}) == {
        "items": [{"double": 4}, {"double": 6}],
        "total": 3,
        "next_offset": None,
    }


def test_no_results_is_an_answer_with_no_items() -> None:
    assert paged_answer([], 0, dict) == {"items": [], "total": 0, "next_offset": None}


def test_an_offset_skips_results_and_total_still_counts_them() -> None:
    results = [_result(0), _result(1), _result(2)]

    assert paged_answer(results, 2, dict) == {"items": [results[2]], "total": 3, "next_offset": None}
    assert paged_answer(results, 3, dict) == {"items": [], "total": 3, "next_offset": None}
    assert paged_answer(results, 9, dict) == {"items": [], "total": 3, "next_offset": None}


def test_following_next_offset_reads_every_result_once_within_the_cap() -> None:
    results = [_result(number, 1000) for number in range(100)]
    results[40] = _result(40, 2 * MAX_RESPONSE_CHARS)

    read: list[int] = []
    offset: int | None = 0
    while offset is not None:
        answer = paged_answer(results, offset, dict)
        assert len(json.dumps(answer, ensure_ascii=False)) <= MAX_RESPONSE_CHARS
        assert answer["total"] == 100
        read.extend(item["paragraph"]["index"] for item in answer["items"])
        offset = answer["next_offset"]

    assert read == list(range(100))
