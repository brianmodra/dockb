"""The items of the MCP tools ``list_documents`` and ``list_chapters`` (``infrastructure/mcp/README_tools.md``)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from dockb.services.mcp_answers import chapter_reference, character_reference

_SETTINGS = (
    "author",
    "narrative_perspective",
    "dialogue_quotes",
    "header_name",
    "nightly_attribution",
    "nightly_pov_analysis",
    "nightly_passage_index",
    "nightly_voice_analysis",
    "pov_suggestions",
)


def document_item(row: Mapping[str, Any], word_count: int) -> dict[str, Any]:
    """One document, from its ``DocumentService.list_all`` row."""
    return {
        "document": {"id": row["id"], "title": row["title"] or ""},
        "settings": {name: row[name] if row[name] is not None else "" for name in _SETTINGS},
        "word_count": word_count,
    }


def chapter_items(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every chapter of one document, from its ``ChapterService.list_by_document`` rows.

    A character is named only from these rows, so an id of a chapter elsewhere names nobody.
    """
    characters = {row["id"]: character_reference(row["id"], row["title"]) for row in rows if row["category"] == "Character"}
    return [
        {
            "chapter": chapter_reference(row["id"], row["title"], row["index"]),
            "category": row["category"],
            "act": row["act"],
            "pov": characters.get(row["pov_id"]),
            "word_count": row["word_count"],
            "mentions": [characters[character_id] for character_id in row["mentions"] if character_id in characters],
            "speakers": [characters[character_id] for character_id in row["spoken"] if character_id in characters],
        }
        for row in rows
    ]
