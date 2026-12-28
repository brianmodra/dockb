"""Finds the character that an MCP caller's id, title or name refers to."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from dockb.models.chapter import folded_name_words


class UnknownCharacterError(LookupError):
    """No character of the document has the id, title or name."""


class AmbiguousCharacterError(LookupError):
    """The name fits several characters, so the caller has to say which one is meant."""

    def __init__(self, characters: Sequence[dict[str, Any]]) -> None:
        super().__init__(f"the name fits {len(characters)} characters")
        self.characters = list(characters)


def characters_named(directory: Sequence[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    """Every row of *directory* that *name* fits: a nickname, the first name, the surname or the full name."""
    wanted = folded_name_words(name)
    if not wanted:
        return []
    return [row for row in directory if wanted in _names(row)]


def resolve_character(directory: Sequence[dict[str, Any]], reference: str) -> dict[str, Any]:
    """The one row of *directory* that *reference* is the id, else the title, else a name of."""
    wanted_title = reference.lower()
    for row in directory:
        if row["id"] == reference:
            return row
    for row in directory:
        if row["title"].lower() == wanted_title:
            return row
    named = characters_named(directory, reference)
    if not named:
        raise UnknownCharacterError(f"no character among {len(directory)} answers to the reference")
    if len(named) > 1:
        raise AmbiguousCharacterError(named)
    return named[0]


def _names(row: dict[str, Any]) -> list[list[str]]:
    first_name, surname = row["first_name"], row["surname"]
    full_name = " ".join([first_name, *(row.get("middle_names") or []), surname])
    return [folded_name_words(name) for name in [*(row["nicknames"] or []), first_name, surname, f"{first_name} {surname}", full_name]]
