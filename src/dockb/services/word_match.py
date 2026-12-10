"""The Word filter's pattern over a paragraph's text.

Typed words that begin with a letter or digit must start a word of the text
(the character before is not a letter or digit); typed words that begin with
punctuation may start inside one. Each typed word may run on into a longer
word, the words follow one another separated by any run of whitespace, and
case is ignored, accented letters included. A typed apostrophe finds a
straight, curly or opening-quote one, a typed double quote finds a straight or
curly one, and a typed ellipsis finds three full stops or the ellipsis character,
with spaces next to it counting for nothing, typed or in the text, because saving a chapter turns typed
punctuation into its typographic form. The
pattern is a Java regular expression for Cypher's ``=~``, which must match
the whole string, hence the surrounding ``.*`` under DOTALL. The editor's
highlight in ``frontend/src/renderer/layout/wordMatch.ts`` applies the same
rule.
"""

from __future__ import annotations

import re
from itertools import pairwise

_WORD_START = r"(?<![\p{L}\p{N}])"
# A typed word may be the start of a longer word, so the rest of that word is
# skipped before the whitespace that leads to the next typed word.
_REST_OF_WORD = r"[\p{L}\p{N}]*"
_REST_OF_WORD_THEN_SPACE = _REST_OF_WORD + r"\s+"
_ANY_APOSTROPHE = "['‘’]"
_ANY_DOUBLE_QUOTE = '["“”]'
_ANY_ELLIPSIS = r"(?:…|\.{3})"
_TYPED_QUOTE = re.compile("['‘’\"“”]")
_TYPED_ELLIPSIS = re.compile(r"\.{3}|…")
_TYPED_SPACED_ELLIPSIS = re.compile(r"\s*(\.{3}|…)\s*")


def word_pattern(words: str) -> str | None:
    """The pattern matching text that contains *words*; None when no word was typed."""
    typed = _TYPED_SPACED_ELLIPSIS.sub(r"\1", words).split()
    if not typed:
        return None
    word_start = _WORD_START if typed[0][0].isalnum() else ""
    return rf"(?isu).*{word_start}" + _REST_OF_WORD_THEN_SPACE.join(_typed_word_pattern(word) for word in typed) + ".*"


def _typed_word_pattern(word: str) -> str:
    """The pattern for one typed *word*, whose ellipses have lost the spaces typed around them.

    An ellipsis may have space on whichever side the word has more text, and
    ends the word before it, which may therefore run on.
    """
    parts = _TYPED_ELLIPSIS.split(word)
    pattern = _literal(parts[0])
    for before, after in pairwise(parts):
        space_before = _REST_OF_WORD + r"\s*" if before else ""
        space_after = r"\s*" if after else ""
        pattern += space_before + _ANY_ELLIPSIS + space_after + _literal(after)
    return pattern


def _literal(text: str) -> str:
    return _TYPED_QUOTE.sub(lambda quote: _ANY_DOUBLE_QUOTE if quote[0] in '"“”' else _ANY_APOSTROPHE, re.escape(text))
