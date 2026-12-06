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


def word_pattern(words: str) -> str | None:
    """The pattern matching text that contains *words*; None when no word was typed."""
    typed = words.split()
    if not typed:
        return None
    return rf"(?is).*{_WORD_START}" + r"\s+".join(re.escape(word) for word in typed) + ".*"
