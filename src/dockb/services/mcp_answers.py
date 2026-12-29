"""The shape that MCP tool answers share (``infrastructure/mcp/README_tools.md``)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from itertools import islice
from typing import Any, TypeVar

from dockb.repositories.passage_repository import FoundPassage
from dockb.services.response_limit import leading_items_that_fit

_Result = TypeVar("_Result")


def chapter_reference(chapter_id: str, title: str, index: int) -> dict[str, Any]:
    """A chapter, with its position in the document from 0."""
    return {"id": chapter_id, "title": title, "index": index}


def character_reference(character_id: str, title: str) -> dict[str, Any]:
    """A character, by the id and title of their chapter."""
    return {"id": character_id, "title": title}


def paragraph_reference(paragraph_id: str, index: int) -> dict[str, Any]:
    """A paragraph, with its position in the chapter from 0."""
    return {"id": paragraph_id, "index": index}


def passage_item(passage: FoundPassage) -> dict[str, Any]:
    """One passage, with the text of its paragraphs."""
    return {
        "chapter": chapter_reference(passage.chapter_id, passage.chapter_title, passage.chapter_index),
        "paragraphs": [{**paragraph_reference(paragraph.id, paragraph.index), "text": paragraph.text} for paragraph in passage.paragraphs],
    }


def paged_answer(results: Sequence[_Result], offset: int, item: Callable[[_Result], dict[str, Any]]) -> dict[str, Any]:
    """The part of *results* from *offset* that fits in one answer, and where the next part starts.

    *item* builds a result's item, and is called only for the results that the answer has room to try.
    """
    total = len(results)
    items = leading_items_that_fit(map(item, islice(results, offset, None)), {"total": total})
    next_offset = offset + len(items)
    return {"items": items, "total": total, "next_offset": next_offset if next_offset < total else None}
