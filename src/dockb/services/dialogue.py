"""Dialogue detection and quotation-mark normalization.

Dialogue spans are read from a chapter's paragraphs as runs of text between
quotation marks of the kind the document uses. Any of the characters in
``DOUBLE_QUOTE_CHARS`` may open or close a double-quoted span; position, not
glyph, decides the role. ``single_quotes`` decides the role of a single mark.
Marks are normalized to the curly opening and closing marks of their kind.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from itertools import pairwise

from dockb.dialogue_quotes import DEFAULT_DIALOGUE_QUOTES, DialogueQuotes
from dockb.services.single_quotes import QuoteRole, closing_single_quote, single_quote_roles

DOUBLE_QUOTE_CHARS = frozenset(
    {
        '"',
        "“",
        "”",
        "„",
        "‟",
        "«",
        "»",
        "〝",
        "〞",
        "〟",
        "＂",
    }
)

OPENING_QUOTE = "“"
CLOSING_QUOTE = "”"
OPENING_SINGLE_QUOTE = "‘"
CLOSING_SINGLE_QUOTE = "’"


@dataclass(frozen=True)
class QuoteCorrection:
    """One quotation mark to rewrite, addressed inside a sentence."""

    paragraph: int
    sentence: int
    offset: int
    replacement: str


@dataclass(frozen=True)
class DialogueSpan:
    """The dialogue text inside one sentence, as character offsets."""

    paragraph: int
    sentence: int
    start: int
    end: int
    group: int
    continues: bool


@dataclass(frozen=True)
class DialogueResult:
    """The dialogue found in a chapter, and the quote fixes it implies."""

    spans: list[DialogueSpan]
    corrections: list[QuoteCorrection]


def find_dialogue(paragraphs: Sequence[Sequence[str]], quotes_used: DialogueQuotes = DEFAULT_DIALOGUE_QUOTES) -> DialogueResult:
    """Find dialogue spans across *paragraphs* and the quote fixes they need.

    Each inner sequence holds one paragraph's sentence texts. An opening mark
    pairs with the mark that closes it in its paragraph. A span left open at
    a paragraph boundary continues when the following paragraph starts with an
    opening mark; otherwise that first mark is an error and no span is kept.
    """
    read_marks = _single_marks if quotes_used == "single" else _double_marks
    chunks = [_chunk(sentences) for sentences in paragraphs]
    marks = [read_marks(offsets, text) for _, offsets, text in chunks]
    glyphs = (OPENING_SINGLE_QUOTE, CLOSING_SINGLE_QUOTE) if quotes_used == "single" else (OPENING_QUOTE, CLOSING_QUOTE)

    spans: list[DialogueSpan] = []
    corrections: list[QuoteCorrection] = []
    group = 0
    dialogue_end = (0, -1)
    for paragraph, paragraph_marks in enumerate(marks):
        for opening in paragraph_marks.openings:
            if (paragraph, opening) <= dialogue_end:
                continue
            dialogue = _read_dialogue(chunks, marks, paragraph, opening, group + 1, glyphs)
            if dialogue is not None:
                group += 1
                spans.extend(dialogue.spans)
                corrections.extend(dialogue.corrections)
                dialogue_end = dialogue.end
    return DialogueResult(spans=spans, corrections=corrections)


@dataclass(frozen=True)
class _ParagraphMarks:
    """The offsets in one paragraph where dialogue may open, and the mark that would close each."""

    openings: list[int]
    closings: dict[int, int]


@dataclass(frozen=True)
class _Dialogue:
    """One logical dialogue, and the paragraph and offset of the mark that closes it."""

    spans: list[DialogueSpan]
    corrections: list[QuoteCorrection]
    end: tuple[int, int]


def _double_marks(_sentence_starts: Sequence[int], text: str) -> _ParagraphMarks:
    offsets = [offset for offset, char in enumerate(text) if char in DOUBLE_QUOTE_CHARS]
    return _ParagraphMarks(openings=offsets, closings=dict(pairwise(offsets)))


def _single_marks(sentence_starts: Sequence[int], text: str) -> _ParagraphMarks:
    roles = single_quote_roles(text, frozenset(sentence_starts))
    openings = [offset for offset, role in roles.items() if role is QuoteRole.OPENING]
    closings = {opening: closing_single_quote(text, roles, opening) for opening in openings}
    return _ParagraphMarks(openings=openings, closings={opening: end for opening, end in closings.items() if end is not None})


def _chunk(sentences: Sequence[str]) -> tuple[list[str], list[int], str]:
    """One paragraph's sentence texts, their start offsets, and joined text."""
    texts = list(sentences)
    offsets: list[int] = []
    position = 0
    for text in texts:
        offsets.append(position)
        position += len(text)
    return texts, offsets, "".join(texts)


def _read_dialogue(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    chunks: list[tuple[list[str], list[int], str]],
    marks: list[_ParagraphMarks],
    paragraph: int,
    opening: int,
    group: int,
    glyphs: tuple[str, str],
) -> _Dialogue | None:
    """Walk one logical dialogue from its opening mark to its close.

    None means the dialogue never closes, so none of its fragments or
    corrections are kept.
    """
    opening_glyph, closing_glyph = glyphs
    spans: list[DialogueSpan] = []
    corrections: list[QuoteCorrection] = []
    while True:
        texts, offsets, text = chunks[paragraph]
        corrections.append(_correction(paragraph, offsets, opening, opening_glyph))
        closing = marks[paragraph].closings.get(opening)
        if closing is not None:
            spans.extend(_fragments(paragraph, texts, offsets, opening + 1, closing, group, continues=False))
            corrections.append(_correction(paragraph, offsets, closing, closing_glyph))
            return _Dialogue(spans=spans, corrections=corrections, end=(paragraph, closing))

        spans.extend(_fragments(paragraph, texts, offsets, opening + 1, len(text), group, continues=True))
        paragraph += 1
        leading = _leading_mark(chunks, marks, paragraph)
        if leading is None:
            return None
        opening = leading


def _leading_mark(chunks: list[tuple[list[str], list[int], str]], marks: list[_ParagraphMarks], paragraph: int) -> int | None:
    """The opening mark that *paragraph* starts with, which continues the dialogue before it."""
    if paragraph >= len(chunks) or not marks[paragraph].openings:
        return None
    leading = marks[paragraph].openings[0]
    return None if chunks[paragraph][2][:leading].strip() else leading


def _correction(paragraph: int, offsets: list[int], offset: int, replacement: str) -> QuoteCorrection:
    """The correction for the quote at paragraph-level *offset*, addressed inside its sentence."""
    sentence = max(index for index, start in enumerate(offsets) if start <= offset)
    return QuoteCorrection(paragraph=paragraph, sentence=sentence, offset=offset - offsets[sentence], replacement=replacement)


def _fragments(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    paragraph: int,
    texts: list[str],
    offsets: list[int],
    start: int,
    end: int,
    group: int,
    *,
    continues: bool,
) -> list[DialogueSpan]:
    """Split one paragraph-level character range into per-sentence spans."""
    fragments = [
        DialogueSpan(
            paragraph=paragraph,
            sentence=sentence,
            start=max(start, offsets[sentence]) - offsets[sentence],
            end=min(end, offsets[sentence] + len(text)) - offsets[sentence],
            group=group,
            continues=False,
        )
        for sentence, text in enumerate(texts)
        if min(end, offsets[sentence] + len(text)) > max(start, offsets[sentence])
    ]
    if fragments and continues:
        fragments[-1] = replace(fragments[-1], continues=True)
    return fragments


def token_spans(tokens: Sequence[tuple[str, str]], spans: Sequence[DialogueSpan]) -> list[tuple[int, int]]:
    """Turn sentence-relative character ranges into inclusive token indices."""
    text_ranges: list[tuple[int, int]] = []
    position = 0
    for text, trailing_ws in tokens:
        text_ranges.append((position, position + len(text)))
        position += len(text) + len(trailing_ws)

    result: list[tuple[int, int]] = []
    for span in spans:
        overlapping = [index for index, (start, end) in enumerate(text_ranges) if span.start < end and span.end > start]
        if overlapping:
            result.append((overlapping[0], overlapping[-1]))
    return result


def token_quote_fixes(
    tokens: Sequence[tuple[str, str]],
    corrections: Sequence[QuoteCorrection],
) -> dict[int, tuple[str, str]]:
    """Turn quote corrections into corrected (text, trailing_ws) per token."""
    text_ranges: list[tuple[int, int]] = []
    position = 0
    for text, trailing_ws in tokens:
        text_ranges.append((position, position + len(text)))
        position += len(text) + len(trailing_ws)

    fixes: dict[int, tuple[str, str]] = {}
    for correction in corrections:
        for index, (start, end) in enumerate(text_ranges):
            if start <= correction.offset < end:
                text, trailing_ws = fixes.get(index, tokens[index])
                relative = correction.offset - start
                fixes[index] = (text[:relative] + correction.replacement + text[relative + 1 :], trailing_ws)
                break
    return fixes
