"""What heads each chapter in an exported file.

A stored title such as ``Setup 8`` is a working label, so headings are built
from the chapter's position, its name and the template.
"""

from __future__ import annotations

from collections.abc import Sequence

from dockb.chapter_numbers import find_chapter_number
from dockb.export.number_words import number_in_words
from dockb.export.template_settings import ChapterHeadingSettings

_UNNUMBERED_NAMES = frozenset({"prologue", "epilogue"})
_SEPARATORS = " \t-–—:"


def number_chapters(titles: Sequence[str]) -> list[int | None]:
    """The number each chapter of a book gets, from the stored *titles* of all its chapters in order.

    A prologue or epilogue has none and is not counted.
    """
    numbers: list[int | None] = []
    count = 0
    for title in titles:
        if _is_unnumbered(title):
            numbers.append(None)
        else:
            count += 1
            numbers.append(count)
    return numbers


def chapter_name(title: str) -> str:
    """The name in a stored chapter *title*: what precedes its sequence number, or the whole title when nothing does."""
    found = find_chapter_number(title)
    name = title[: found.start].rstrip(_SEPARATORS) if found is not None else ""
    return name or title


def heading_lines(title: str, number: int | None, settings: ChapterHeadingSettings) -> list[str]:
    """The one or two lines that head the chapter with stored *title* and *number*."""
    name = chapter_name(title)
    if _is_unnumbered(title):
        lines = [name]
    else:
        numbered = " ".join(part for part in (settings.label.strip(), _number_text(number, settings)) if part)
        lines = [part for part in (numbered, name if settings.name_shown else "") if part]
        if settings.name_position == "same_line":
            lines = [": ".join(lines)]
    return [line.upper() for line in lines] if settings.capitals == "all" else lines


def _is_unnumbered(title: str) -> bool:
    return chapter_name(title).strip().lower() in _UNNUMBERED_NAMES


def _number_text(number: int | None, settings: ChapterHeadingSettings) -> str:
    if number is None or settings.number == "none":
        return ""
    return number_in_words(number) if settings.number == "words" else str(number)
