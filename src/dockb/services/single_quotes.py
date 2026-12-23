"""Tells single quotation marks from apostrophes.

The rules are specified in ``README_dialogue_quotes.md``.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from enum import Enum

SINGLE_QUOTE_CHARS = frozenset({"'", "‘", "’"})

_BEFORE_A_WORD = '-–—([{"“”„‟«»'
_CLOSING_PUNCTUATION = ".,;:!?)]}"
_SHORT_FORM = re.compile(r"(?:tis|twas|twere|twould|em|til|n|\d\ds?)(?![^\W_])", re.IGNORECASE)


class QuoteRole(Enum):
    """What a single mark does in its paragraph."""

    OPENING = "opening"
    CLOSING = "closing"
    APOSTROPHE = "apostrophe"


def single_quote_roles(text: str, sentence_starts: Collection[int] = ()) -> dict[int, QuoteRole]:
    """The role of each single mark in *text*, one paragraph, by its offset.

    A mark that fits no role, such as one with a space on each side, is left out.
    """
    roles: dict[int, QuoteRole] = {}
    for index, char in enumerate(text):
        if char in SINGLE_QUOTE_CHARS:
            role = _role(text, index, sentence_starts)
            if role is not None:
                roles[index] = role
    return roles


def _role(text: str, index: int, sentence_starts: Collection[int]) -> QuoteRole | None:
    before = text[index - 1] if index > 0 else " "
    after = text[index + 1] if index + 1 < len(text) else " "
    starts_sentence = index in sentence_starts
    ends_sentence = index + 1 in sentence_starts
    starts_word = starts_sentence or before.isspace() or before in _BEFORE_A_WORD or before in SINGLE_QUOTE_CHARS
    if before.isalnum() and after.isalnum() and not starts_sentence and not ends_sentence:
        return QuoteRole.APOSTROPHE
    if starts_word and not after.isspace():
        if text[index] == "’" and after.isalnum() or _SHORT_FORM.match(text, index + 1):
            return QuoteRole.APOSTROPHE
        if after not in _CLOSING_PUNCTUATION or text.startswith("...", index + 1):
            return QuoteRole.OPENING
    if not before.isspace() and (ends_sentence or not after.isalnum()):
        return QuoteRole.CLOSING
    return None


def closing_single_quote(text: str, roles: Mapping[int, QuoteRole], opening: int) -> int | None:
    """The offset of the mark that closes the quote opened at *opening*, or None when nothing does.

    Speech nearly always ends in punctuation, so a mark after a letter, which may
    be a possessive, closes the quote only when no better one comes first.
    """
    possible_possessive: int | None = None
    for index in sorted(offset for offset in roles if offset > opening):
        if roles[index] is QuoteRole.CLOSING:
            if not text[index - 1].isalnum():
                return index
            if possible_possessive is None:
                possible_possessive = index
        elif roles[index] is QuoteRole.OPENING and possible_possessive is not None:
            return possible_possessive
    return possible_possessive
