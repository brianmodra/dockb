"""The shape that MCP tool answers share (``infrastructure/mcp/README_tools.md``)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from dockb.services.response_limit import leading_paragraphs_that_fit


def chapter_reference(chapter_id: str, title: str, index: int) -> dict[str, Any]:
    """A chapter, with its position in the document from 0."""
    return {"id": chapter_id, "title": title, "index": index}


def character_reference(character_id: str, title: str) -> dict[str, Any]:
    """A character, by the id and title of their chapter."""
    return {"id": character_id, "title": title}


def paragraph_reference(paragraph_id: str, index: int) -> dict[str, Any]:
    """A paragraph, with its position in the chapter from 0."""
    return {"id": paragraph_id, "index": index}


def paged_answer(results: Sequence[dict[str, Any]], offset: int) -> dict[str, Any]:
    """The part of *results* from *offset* that fits in one answer, and where the next part starts."""
    total = len(results)
    items = leading_paragraphs_that_fit(results[offset:], {"total": total})
    next_offset = offset + len(items)
    return {"items": items, "total": total, "next_offset": next_offset if next_offset < total else None}
