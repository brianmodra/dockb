"""The cap on what one MCP tool answer holds (``README_mcp_auth.md`` §4)."""

from __future__ import annotations

import json
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from typing import Any

# Counted in characters of the answer's JSON. The transport sends that JSON twice, as text and as structured content.
MAX_RESPONSE_CHARS = 30_000

# Room for the brackets around the paragraphs and for the fields that say where the next answer starts.
_PAGING_CHARS = 100

_SEPARATOR_CHARS = 2


def leading_paragraphs_that_fit(paragraphs: Sequence[dict[str, Any]], rest_of_answer: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The first of *paragraphs* that fit in one answer beside *rest_of_answer*.

    At least one is always returned, so that a caller asking for part after part
    reaches the end: a first paragraph too long for an answer keeps only its
    leading sentences.
    """
    room = MAX_RESPONSE_CHARS - _PAGING_CHARS - _json_chars(rest_of_answer)
    fitting: list[dict[str, Any]] = []
    for paragraph in paragraphs:
        needed = _json_chars(paragraph) + _SEPARATOR_CHARS
        if needed > room:
            break
        fitting.append(paragraph)
        room -= needed
    if paragraphs and not fitting:
        return [_shortened(paragraphs[0], room)]
    return fitting


def _shortened(paragraph: dict[str, Any], room: int) -> dict[str, Any]:
    sentence_counts = range(len(paragraph["sentences"]) + 1)
    fitting = bisect_right(sentence_counts, room, key=lambda count: _json_chars(_with_leading_sentences(paragraph, count)))
    return _with_leading_sentences(paragraph, max(fitting - 1, 0))


def _with_leading_sentences(paragraph: dict[str, Any], count: int) -> dict[str, Any]:
    """*paragraph* with its first *count* sentences, its search marks kept only for those."""
    sentences = paragraph["sentences"][:count]
    shortened = {**paragraph, "sentences": sentences, "sentences_omitted": len(paragraph["sentences"]) - count}
    for marks, sentence_key in (("matched_sentence_ids", "id"), ("matched_sentence_indexes", "index")):
        if marks in paragraph:
            kept = {sentence[sentence_key] for sentence in sentences}
            shortened[marks] = [mark for mark in paragraph[marks] if mark in kept]
    return shortened


def _json_chars(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False))
