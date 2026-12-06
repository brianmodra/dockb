"""The Word filter's pattern over a paragraph's text.

Each typed word must start a word of the text — the character before it is
not a letter or digit — and may run on into a longer word; the words follow
one another separated by any run of whitespace, and case is ignored. The
pattern is a Java regular expression for Cypher's ``=~``, which must match
the whole string, hence the surrounding ``.*`` under DOTALL. The editor's
highlight in ``frontend/src/renderer/layout/wordMatch.ts`` applies the same
rule.
"""

from __future__ import annotations

import re

_WORD_START = r"(?<![\p{L}\p{N}])"
# A typed word may be the start of a longer word, so the rest of that word is
# skipped before the whitespace that leads to the next typed word.
_REST_OF_WORD_THEN_SPACE = r"[\p{L}\p{N}]*\s+"


def word_pattern(words: str) -> str | None:
    """The pattern matching text that contains *words*; None when no word was typed."""
    typed = words.split()
    if not typed:
        return None
    return rf"(?is).*{_WORD_START}" + _REST_OF_WORD_THEN_SPACE.join(re.escape(word) for word in typed) + ".*"
