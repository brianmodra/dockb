"""The cap on what one MCP tool answer holds (``README_mcp_auth.md`` §4)."""

from __future__ import annotations

import json
from bisect import bisect_right
from collections.abc import Iterable, Mapping
from typing import Any

# Counted in characters of the answer's JSON. The transport sends that JSON twice, as text and as structured content.
MAX_RESPONSE_CHARS = 30_000

# Room for the brackets around the items and for the fields that say where the next answer starts.
_PAGING_CHARS = 100

_SEPARATOR_CHARS = 2

# The lists that mark sentences of the same item, and the sentence field that each one holds.
_MARKS = {"matched_sentence_ids": "id", "matched_sentence_indexes": "index"}


def leading_items_that_fit(items: Iterable[dict[str, Any]], rest_of_answer: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The first of *items* that fit in one answer beside *rest_of_answer*.

    At least one is always returned, so that a caller asking for part after part
    reaches the end: a first item too long for an answer loses the end of its
    longest lists and texts. No item is taken from *items* after the answer is full, because an
    item can cost a query to build.
    """
    room = MAX_RESPONSE_CHARS - _PAGING_CHARS - json_chars(rest_of_answer)
    fitting: list[dict[str, Any]] = []
    for item in items:
        needed = json_chars(item) + _SEPARATOR_CHARS
        if needed > room:
            return fitting or [_shortened(item, room)]
        fitting.append(item)
        room -= needed
    return fitting


def _shortened(item: dict[str, Any], room: int) -> dict[str, Any]:
    """*item* without the end of its longest list or text, and of the next longest while it is still too long."""
    fields = [name for name, value in item.items() if isinstance(value, (list, str)) and name not in _MARKS]
    for name in sorted(fields, key=lambda name: json_chars(item[name]), reverse=True):
        if json_chars(item) <= room:
            break
        item = _with_shortened_field(item, name, room)
    return item


def _with_shortened_field(item: dict[str, Any], name: str, room: int) -> dict[str, Any]:
    kept_counts = range(len(item[name]) + 1)
    fitting = bisect_right(kept_counts, room, key=lambda count: json_chars(_with_leading_entries(item, name, count)))
    return _with_leading_entries(item, name, max(fitting - 1, 0))


def _with_leading_entries(item: dict[str, Any], name: str, count: int) -> dict[str, Any]:
    """*item* with the first *count* entries of its list or text *name*, its search marks kept only for the sentences left."""
    entries = item[name][:count]
    shortened = {**item, name: entries, f"{name}_omitted": len(item[name]) - count}
    if name == "sentences":
        for marks, sentence_key in _MARKS.items():
            if marks in item:
                kept = {sentence[sentence_key] for sentence in entries}
                shortened[marks] = [mark for mark in item[marks] if mark in kept]
    return shortened


def json_chars(value: object) -> int:
    """How much of an answer's cap *value* takes."""
    return len(json.dumps(value, ensure_ascii=False))
