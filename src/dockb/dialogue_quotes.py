"""The kinds of quotation mark a document can put its dialogue in."""

from __future__ import annotations

from typing import Literal

DialogueQuotes = Literal["double", "single"]

DEFAULT_DIALOGUE_QUOTES: DialogueQuotes = "double"
