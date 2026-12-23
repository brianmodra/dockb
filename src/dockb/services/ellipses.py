"""Tidying of ellipses: three full stops become one ellipsis character, with a space on each side."""

from __future__ import annotations

import re
from dataclasses import replace

from dockb.infrastructure.markdown.spans import merge_runs
from dockb.models.formatting import FormatRun
from dockb.services.dialogue import DOUBLE_QUOTE_CHARS
from dockb.services.single_quotes import BEFORE_A_WORD

ELLIPSIS = "…"

_ELLIPSIS = re.compile(r"(?:(?<!\.)\.{3}(?!\.)|…)")
_SPACED_ELLIPSIS = re.compile(rf"(?P<before>\s*){_ELLIPSIS.pattern}(?P<after>\s*)")
_OPENING_DOUBLE_QUOTES = "“„‟«〝"
_CLOSING_DOUBLE_QUOTES = "”»〞〟"
_OPENING_BRACKETS = "(["
_CLOSING_PUNCTUATION = ".,;:!?)]"


def tidy_ellipses(text: str, runs: list[FormatRun]) -> tuple[str, list[FormatRun]]:
    """*text*, one paragraph, with its ellipses tidied, and *runs* moved to cover the same characters.

    A newline beside an ellipsis stands for its space, because the canonical
    text holds one sentence per line.
    """
    tidied = ""
    # Holds the new offset of each character of *text*, or None for whitespace that was replaced.
    moved_to: list[int | None] = []
    position = 0
    for match in _SPACED_ELLIPSIS.finditer(text):
        follows_ellipsis = match.start() == position and position > 0
        before = "" if follows_ellipsis else _space_before(text, match)
        after = _space_after(text, match)
        moved_to.extend(range(len(tidied), len(tidied) + match.start() - position))
        tidied += text[position : match.start()]
        if before + ELLIPSIS + after == match.group():
            moved_to.extend(range(len(tidied), len(tidied) + len(match.group())))
        else:
            moved_to.extend([None] * len(match["before"]))
            moved_to.extend([len(tidied) + len(before)] * (match.start("after") - match.end("before")))
            moved_to.extend([None] * len(match["after"]))
        tidied += before + ELLIPSIS + after
        position = match.end()
    moved_to.extend(range(len(tidied), len(tidied) + len(text) - position))
    tidied += text[position:]
    return (text, runs) if tidied == text else (tidied, _move_runs(runs, moved_to))


def _move_runs(runs: list[FormatRun], moved_to: list[int | None]) -> list[FormatRun]:
    moved: list[FormatRun] = []
    for run in runs:
        offsets = [offset for offset in moved_to[run.start : run.end] if offset is not None]
        if offsets:
            moved.append(replace(run, start=offsets[0], end=offsets[-1] + 1))
    return merge_runs(moved)


def _space_before(text: str, match: re.Match[str]) -> str:
    preceding = text[: match.start()]
    if not preceding or preceding[-1] in _OPENING_BRACKETS or _ends_with_opening_quote(preceding):
        return ""
    return _one_space(match["before"])


def _space_after(text: str, match: re.Match[str]) -> str:
    following = text[match.end() :]
    if _ELLIPSIS.match(text, match.end()):
        return _one_space(match["after"])
    hard_break = following.startswith("\\\n")
    if not following or hard_break or following[0] in _CLOSING_PUNCTUATION or _starts_with_closing_quote(text, match.end()):
        return ""
    return _one_space(match["after"])


def _one_space(whitespace: str) -> str:
    return "\n" if "\n" in whitespace else " "


def _ends_with_opening_quote(preceding: str) -> bool:
    quote = preceding[-1]
    if quote in DOUBLE_QUOTE_CHARS:
        return not _closes_dialogue(preceding, len(preceding) - 1)
    if quote == "'":
        return len(preceding) == 1 or preceding[-2].isspace() or preceding[-2] in BEFORE_A_WORD or preceding[-2] in DOUBLE_QUOTE_CHARS
    return quote == "‘"


def _starts_with_closing_quote(text: str, index: int) -> bool:
    """Whether a closing quote is at *index*, where a single mark before a letter or digit is an apostrophe, as in ’twas."""
    if text[index] in DOUBLE_QUOTE_CHARS:
        return _closes_dialogue(text, index)
    return text[index] in "’'" and not text[index + 1 : index + 2].isalnum()


def _closes_dialogue(text: str, index: int) -> bool:
    """Whether the double quote at *index* closes a quote: by its shape, or by its position when both ends look alike."""
    if text[index] in _OPENING_DOUBLE_QUOTES:
        return False
    if text[index] in _CLOSING_DOUBLE_QUOTES:
        return True
    return sum(char in DOUBLE_QUOTE_CHARS for char in text[:index]) % 2 == 1
