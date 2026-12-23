"""The format-neutral plan of an exported file.

Every rule about headings, styles, text and title pages is applied here, so a
format writer only turns the plan into bytes.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import groupby
from typing import Final, Literal, TypeAlias

from dockb.dialogue_quotes import DEFAULT_DIALOGUE_QUOTES, DialogueQuotes
from dockb.exceptions import ChapterMismatchError, DocumentFormatError, UnreadableChapterError
from dockb.export.chapter_headings import heading_lines
from dockb.export.contact import ContactDetails
from dockb.export.dialogue_conversion import TypedParagraph, convert_dialogue
from dockb.export.template_settings import HEADER_PLACEHOLDER, TemplateSettings, TextStyle
from dockb.infrastructure.changes.detect_changes import NewParagraph, detect_changes
from dockb.models.chapter import Chapter
from dockb.models.formatting import Decoration, Family, FormatRun, Style, Weight
from dockb.services.dialogue import DOUBLE_QUOTE_CHARS
from dockb.services.single_quotes import SINGLE_QUOTE_CHARS

ParagraphStyle = Literal["body", "first_paragraph", "reading_quote", "writing_quote"]

_QUOTE_MARKS = DOUBLE_QUOTE_CHARS | SINGLE_QUOTE_CHARS
_UNPRINTABLE = re.compile("[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_WORD_COUNT_UNITS = {"nearest_100": 100, "nearest_1000": 1000}


@dataclass(frozen=True)
class BookDetails:
    """What an export needs to know of the document besides its chapters.

    An empty *header_name* stands for the last word of *byline*. *characters* are the titles of its character chapters.
    """

    title: str
    byline: str
    header_name: str = ""
    dialogue_quotes: DialogueQuotes = DEFAULT_DIALOGUE_QUOTES
    characters: Collection[str] = ()


@dataclass(frozen=True)
class PlannedChapter:
    """A chapter to export: its stored title, its number in the book, and its file's content."""

    title: str
    number: int | None
    markdown: str


@dataclass(frozen=True)
class TextRun:
    """Text in one look; None follows the paragraph's style. A newline in *text* breaks the line."""

    text: str
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    font: str | None = None
    size_pt: float | None = None


@dataclass(frozen=True)
class Heading:
    """The lines that head a chapter."""

    lines: tuple[str, ...]


@dataclass(frozen=True)
class StyledParagraph:
    """A paragraph, of whose text the first *drop_cap_length* characters are enlarged."""

    style: ParagraphStyle
    runs: tuple[TextRun, ...]
    drop_cap_length: int = 0


@dataclass(frozen=True)
class SceneBreak:
    """A scene break and the marker it prints, which may be empty."""

    marker: str


Block: TypeAlias = Heading | StyledParagraph | SceneBreak


class PageNumber:  # pylint: disable=too-few-public-methods
    """Stands for the number of the page a running header is printed on."""


PAGE_NUMBER: Final = PageNumber()


@dataclass(frozen=True)
class TitlePage:
    """The lines of a title page; *word_count* and *byline* are None when they are not shown."""

    contact_lines: tuple[str, ...]
    word_count: str | None
    title: str
    byline: str | None


@dataclass(frozen=True)
class ExportPlan:
    """A whole exported file, in the look of *template*."""

    template: TemplateSettings
    title_page: TitlePage | None
    running_header: tuple[str | PageNumber, ...] | None
    blocks: tuple[Block, ...]


def plan_export(
    book: BookDetails, chapters: Sequence[PlannedChapter], template: TemplateSettings, *, title_page: TitlePage | None = None
) -> ExportPlan:
    """The plan of a file holding *chapters*; raises UnreadableChapterError naming one that cannot be read."""
    blocks: list[Block] = []
    for chapter in chapters:
        blocks.append(Heading(tuple(_printable(line) for line in heading_lines(chapter.title, chapter.number, template.chapter_heading))))
        blocks.extend(_chapter_blocks(chapter, book, template))
    return ExportPlan(template, title_page, _running_header(book, template), tuple(blocks))


# ---------------------------------------------------------------- chapters


def _chapter_blocks(chapter: PlannedChapter, book: BookDetails, template: TemplateSettings) -> Iterator[Block]:
    paragraphs, breaks_before = _read(chapter)
    texts = [paragraph.text for paragraph in paragraphs]
    printed = template.text.dialogue_quotes
    if printed != "as_typed":
        typed = [TypedParagraph(paragraph.text, paragraph.manual_speakers) for paragraph in paragraphs]
        texts = convert_dialogue(typed, book.dialogue_quotes, printed, characters=book.characters)
    for index, paragraph in enumerate(paragraphs):
        if index in breaks_before:
            yield SceneBreak(template.text.scene_break_marker)
        style = _paragraph_style(paragraph, starts_scene=index == 0 or index in breaks_before)
        runs = _text_runs(texts[index], paragraph.format_runs, getattr(template, style), template)
        has_drop_cap = index == 0 and style == "first_paragraph" and template.drop_cap.position != "none"
        yield StyledParagraph(style, runs, _drop_cap_length("".join(run.text for run in runs)) if has_drop_cap else 0)


def _read(chapter: PlannedChapter) -> tuple[list[NewParagraph], set[int]]:
    """The chapter file's paragraphs, and the indexes of those with a scene break before them.

    Compared with an empty chapter, every paragraph in the file is a new one.
    """
    try:
        content = detect_changes(chapter.markdown, lambda _: None, lambda _, title: Chapter(title=title))
    except (ChapterMismatchError, DocumentFormatError, ValueError) as exc:
        raise UnreadableChapterError(f"{chapter.title}: {exc}") from exc
    return content.new, {placed.before_new for placed in content.scene_breaks if placed.before_new is not None}


def _paragraph_style(paragraph: NewParagraph, *, starts_scene: bool) -> ParagraphStyle:
    if paragraph.layout_kind == "quoted":
        return "writing_quote" if paragraph.layout_variant == "writing" else "reading_quote"
    return "first_paragraph" if starts_scene else "body"


def _drop_cap_length(text: str) -> int:
    """How many characters to enlarge: any quote marks and the letter or digit after them, or none when there is no such letter."""
    letter = next((index for index, char in enumerate(text) if char not in _QUOTE_MARKS), len(text))
    if letter == len(text) or not text[letter].isalnum():
        return 0
    end = letter + 1
    while end < len(text) and unicodedata.combining(text[end]):
        end += 1
    return end


# ---------------------------------------------------------------- text


def _printable(text: str) -> str:
    """*text* without the characters that XML, and so a Word file, cannot hold."""
    return _UNPRINTABLE.sub("", text)


def _text_runs(text: str, formats: Sequence[FormatRun], style: TextStyle, template: TemplateSettings) -> tuple[TextRun, ...]:
    """A paragraph's text as it is printed, cut where its look changes."""
    looks = _looks(len(text), formats, style, template)
    printed = [(char, looks[index]) for index, char in _printed_characters(text) if _printable(char)]
    return tuple(replace(look, text="".join(char for char, _ in group)) for look, group in groupby(printed, key=lambda item: item[1]))


def _printed_characters(text: str) -> Iterator[tuple[int, str]]:
    """Each character to print with the offset in *text* whose look it takes, once its lines are joined."""
    offset = 0
    join: tuple[int, str] | None = None
    for line in text.split("\n"):
        words = line.rstrip()
        breaks_line = words.endswith("\\")
        if breaks_line:
            words = words[:-1].rstrip()
        if words:
            if join is not None:
                yield join
            yield from ((offset + column, char) for column, char in enumerate(words))
            join = None
        line_end = offset + len(line)
        if breaks_line:
            join = (line_end - 1, "\n")
        elif words:
            join = (line_end, " ")
        offset = line_end + 1


def _looks(length: int, formats: Sequence[FormatRun], style: TextStyle, template: TemplateSettings) -> list[TextRun]:
    """The look of each character, as a run without text. A later run is nested in an earlier one, so it adds to it."""
    looks = [TextRun("")] * (length + 1)
    for run in formats:
        for index in range(run.start, min(run.end, length)):
            looks[index] = _with_format(looks[index], run, style, template)
    return looks


def _with_format(look: TextRun, run: FormatRun, style: TextStyle, template: TemplateSettings) -> TextRun:
    if run.weight is not Weight._:
        look = replace(look, bold=run.weight is Weight.BOLD)
    if run.style is not Style._:
        look = replace(look, italic=run.style is Style.ITALIC)
    if run.decoration is not Decoration._:
        look = replace(look, underline=run.decoration is Decoration.UNDERLINE)
    if template.text.keep_monospace and run.family is not Family._:
        look = replace(look, font=template.text.monospace_font if run.family is Family.MONOSPACE else None)
    if template.text.keep_sizes and run.size:
        look = replace(look, size_pt=style.size_pt * float(run.size.removesuffix("em")))
    return look


# ---------------------------------------------------------------- running header and title page


def default_header_name(byline: str) -> str:
    """The name a running header shows when the document has none of its own."""
    return (byline.split() or [""])[-1]


def _running_header(book: BookDetails, template: TemplateSettings) -> tuple[str | PageNumber, ...] | None:
    if not template.running_header.enabled:
        return None
    name = book.header_name.strip() or default_header_name(book.byline)
    text = template.running_header.text if name else _without_name(template.running_header.text)
    values = {"name": name, "title": book.title, "TITLE": book.title.upper()}
    parts: list[str | PageNumber] = [""]
    # Splitting on the pattern's group puts the names of placeholders at the odd positions.
    for index, piece in enumerate(HEADER_PLACEHOLDER.split(text)):
        if index % 2 and piece == "page":
            parts += [PAGE_NUMBER, ""]
        else:
            parts[-1] = f"{parts[-1]}{_printable(values[piece] if index % 2 else piece)}"
    return tuple(part for part in parts if part != "") or None


def _without_name(text: str) -> str:
    """*text* without ``{name}`` and the separator that belongs to it."""
    after = re.sub(r"\{name\}[^{}]*(?=\{)", "", text)
    return re.sub(r"(\})[^{}]*\{name\}|\{name\}", r"\1", after)


def plan_title_page(book: BookDetails, contact: ContactDetails, word_count: int, template: TemplateSettings) -> TitlePage | None:
    """The title page *template* asks for, or None when it has none. Empty details have no line."""
    settings = template.title_page
    if not settings.enabled:
        return None
    details = (contact.legal_name, *contact.address.splitlines(), contact.email, contact.phone) if settings.contact_details else ()
    byline = _printable(book.byline).strip()
    return TitlePage(
        contact_lines=tuple(_printable(line).strip() for line in details if _printable(line).strip()),
        word_count=None if settings.word_count == "none" else _word_count_text(word_count, _WORD_COUNT_UNITS.get(settings.word_count)),
        title=_printable(book.title).upper(),
        byline=f"by {byline}" if byline else None,
    )


def _word_count_text(count: int, unit: int | None) -> str:
    rounded = (count + unit // 2) // unit * unit if unit is not None else 0
    if rounded:
        return f"about {rounded:,} words"
    return f"{count:,} word{'' if count == 1 else 's'}"
