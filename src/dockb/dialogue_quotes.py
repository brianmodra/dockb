"""The kinds of quotation mark a document can put its dialogue in."""

from __future__ import annotations

from typing import Literal

DialogueQuotes = Literal["double", "single"]

DEFAULT_DIALOGUE_QUOTES: DialogueQuotes = "double"


def stored_dialogue_quotes(value: object) -> DialogueQuotes:
    """The kind that a stored *value* stands for, where a missing or unknown one is the default."""
    return "single" if value == "single" else DEFAULT_DIALOGUE_QUOTES
