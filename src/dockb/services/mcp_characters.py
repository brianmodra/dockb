"""The items of the MCP tools ``find_character`` and ``get_character`` (``infrastructure/mcp/README_tools.md``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from dockb.services.chapter_front_matter import CharacterAttributes
from dockb.services.mcp_answers import character_reference


def found_character_item(row: Mapping[str, Any]) -> dict[str, Any]:
    """One character that a search found."""
    return {"character": character_reference(row["id"], row["title"])}


def character_item(row: Mapping[str, Any], attributes: CharacterAttributes, descriptions: Mapping[str, str]) -> dict[str, Any]:
    """Who one character is; *descriptions* is their entry of ``ChapterRepository.character_descriptions``."""
    return {
        **found_character_item(row),
        "names": {
            "first_name": attributes.first_name,
            "middle_names": attributes.middle_names,
            "surname": attributes.surname,
            "nicknames": attributes.nicknames,
        },
        "age": attributes.age,
        "location": attributes.location,
        "gender": attributes.gender,
        "role": descriptions.get("role", ""),
        "occupation": descriptions.get("occupation", ""),
    }
