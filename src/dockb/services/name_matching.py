"""Reads a sentence as the words a character's name can be matched against."""

from __future__ import annotations

from typing import Any

from dockb.models.token import POS

NAME_HYPHENS = frozenset({"-", "–", "—"})
_NAME_PARTS = frozenset({"compound", "nsubj"})
_MISTAKEN_FOR_NAMES = frozenset({POS.NOUN, POS.ADJ, POS.INTJ, POS.X})


def _may_start_name(token: Any, *, starts_sentence: bool) -> bool:
    """Whether a name can start at *token*.

    spaCy often takes an uncommon name for an ordinary noun or adjective, so a capital letter is
    enough for those. It is not enough for a grammatical word ("Will he come?") or for a verb that
    opens a sentence ("Mark my words"), where the capital says nothing about a name.
    """
    if token.pos == POS.PROPN:
        return True
    if not token.text[:1].isupper():
        return False
    return token.pos in _MISTAKEN_FOR_NAMES or (token.pos == POS.VERB and not starts_sentence)


def matching_words(sentence: Any) -> list[tuple[str, bool, int]]:
    """A sentence's name-matching words with their token indexes, skipping only dep-licensed hyphens."""
    words: list[tuple[str, bool, int]] = []
    tokens = list(sentence.tokens)
    previous_dep = ""
    position = 0
    while position < len(tokens):
        token = tokens[position]
        if token.pos in (POS.PUNCT, POS.PART):
            if token.pos == POS.PUNCT and token.dep and token.text in NAME_HYPHENS:
                following = tokens[position + 1] if position + 1 < len(tokens) else None
                licensed = (
                    token.dep == "punct"
                    and previous_dep in _NAME_PARTS
                    and following is not None
                    and following.pos == POS.PROPN
                    and following.dep in _NAME_PARTS
                )
                if not licensed:
                    words.append((token.text.lower(), False, position))
                    previous_dep = ""
                position += 1
                continue
            position += 1
            continue
        words.append((token.text.lower(), _may_start_name(token, starts_sentence=not words), position))
        previous_dep = token.dep if token.pos == POS.PROPN else ""
        position += 1
    return words
