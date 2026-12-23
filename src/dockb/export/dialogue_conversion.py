"""Printing dialogue in another kind of quote than the manuscript is typed in."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import accumulate

from dockb.dialogue_quotes import DialogueQuotes
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.utterance import UNRESOLVED_CHARACTER_ID
from dockb.services.dialogue import (
    CLOSING_QUOTE,
    CLOSING_SINGLE_QUOTE,
    DOUBLE_QUOTE_CHARS,
    OPENING_QUOTE,
    OPENING_SINGLE_QUOTE,
    DialogueSpan,
    find_dialogue,
)
from dockb.services.single_quotes import SINGLE_QUOTE_CHARS, QuoteRole, closing_single_quote, single_quote_roles
from dockb.services.utterances import build_utterances, resolve_manual_speakers

_STRAIGHT_MARKS = frozenset({"'", '"', "＂"})


@dataclass(frozen=True)
class _Kind:
    """The marks one kind of quote is printed with, and the marks that need no change to be printed in it."""

    straight: str
    opening: str
    closing: str
    usual: frozenset[str]


_KINDS: Mapping[DialogueQuotes, _Kind] = {
    "single": _Kind("'", OPENING_SINGLE_QUOTE, CLOSING_SINGLE_QUOTE, SINGLE_QUOTE_CHARS),
    "double": _Kind('"', OPENING_QUOTE, CLOSING_QUOTE, frozenset({'"', OPENING_QUOTE, CLOSING_QUOTE})),
}


@dataclass(frozen=True)
class TypedParagraph:
    """One paragraph's text as its chapter file holds it, and its ``data-speakers`` entries."""

    text: str
    manual_speakers: Sequence[str] = ()


@dataclass(frozen=True)
class _Quotation:
    """The part of one quote that lies in one paragraph; *closing* is None when the quote runs on."""

    paragraph: int
    opening: int
    closing: int | None


def convert_dialogue(
    paragraphs: Sequence[TypedParagraph], typed: DialogueQuotes, printed: DialogueQuotes, *, characters: Collection[str]
) -> list[str]:
    """The text of a chapter's *paragraphs* with its dialogue in *printed* quotes; every text keeps its length.

    *characters* are the titles of the document's character chapters, which
    decide whether a speaker correction names anybody.
    """
    sentences = [_sentences(paragraph.text) for paragraph in paragraphs]
    converted = [list(paragraph.text) for paragraph in paragraphs]
    for quotation in _dialogue(paragraphs, sentences, typed, characters):
        chars = converted[quotation.paragraph]
        _print_as(chars, quotation.opening, _KINDS[printed], QuoteRole.OPENING)
        if quotation.closing is not None:
            _print_as(chars, quotation.closing, _KINDS[printed], QuoteRole.CLOSING)
        if typed != printed:
            text = paragraphs[quotation.paragraph].text
            starts = _starts(sentences[quotation.paragraph])
            for opening, closing in _nested_pairs(text, starts, quotation, printed):
                _print_as(chars, opening, _KINDS[typed], QuoteRole.OPENING)
                _print_as(chars, closing, _KINDS[typed], QuoteRole.CLOSING)
    return ["".join(chars) for chars in converted]


def _sentences(text: str) -> list[str]:
    """*text* cut after each line, except where a backslash makes the line break part of the sentence."""
    sentences = [""]
    for line in text.splitlines(keepends=True):
        sentences[-1] += line
        if not line.endswith("\\\n"):
            sentences.append("")
    return [sentence for sentence in sentences if sentence]


def _starts(sentences: Sequence[str]) -> list[int]:
    return list(accumulate((len(sentence) for sentence in sentences[:-1]), initial=0))


def _dialogue(
    paragraphs: Sequence[TypedParagraph], sentences: Sequence[Sequence[str]], typed: DialogueQuotes, characters: Collection[str]
) -> Iterator[_Quotation]:
    """The chapter's quotes, leaving out those the writer marked as not dialogue."""
    spans = find_dialogue(sentences, typed).spans
    not_dialogue = _groups_not_dialogue(paragraphs, sentences, spans, characters)
    pieces: dict[tuple[int, int], list[DialogueSpan]] = {}
    for span in spans:
        if span.group not in not_dialogue:
            pieces.setdefault((span.group, span.paragraph), []).append(span)
    for (_, paragraph), piece in pieces.items():
        starts = _starts(sentences[paragraph])
        first, last = piece[0], piece[-1]
        closing = None if last.continues else starts[last.sentence] + last.end
        yield _Quotation(paragraph, opening=starts[first.sentence] + first.start - 1, closing=closing)


def _groups_not_dialogue(
    paragraphs: Sequence[TypedParagraph],
    sentences: Sequence[Sequence[str]],
    spans: Sequence[DialogueSpan],
    characters: Collection[str],
) -> set[int]:
    """The dialogue groups that a ``data-speakers`` entry says nobody speaks."""
    if not any(paragraph.manual_speakers for paragraph in paragraphs):
        return set()
    models = [_model(str(index), paragraph, sentences[index]) for index, paragraph in enumerate(paragraphs)]
    utterances = build_utterances(models, spans)
    verdicts = resolve_manual_speakers(models, utterances, {title.lower(): title for title in characters})
    unspoken = {
        utterance_id
        for utterance_id, verdict in verdicts.items()
        if verdict.character_id == UNRESOLVED_CHARACTER_ID and not verdict.speaker_unknown
    }
    return {utterance.group for utterance in utterances if utterance.id in unspoken}


def _model(paragraph_id: str, paragraph: TypedParagraph, sentences: Sequence[str]) -> Paragraph:
    model = Paragraph(id=paragraph_id, manual_speakers=list(paragraph.manual_speakers))
    for text in sentences:
        sentence = Sentence()
        sentence.set_text(text)
        model.sentences.append(sentence)
    return model


def _nested_pairs(text: str, sentence_starts: Sequence[int], quotation: _Quotation, kind: DialogueQuotes) -> list[tuple[int, int]]:
    """The opening and closing offsets of each *kind* of quote that lies whole inside *quotation*."""
    start = quotation.opening + 1
    end = len(text) if quotation.closing is None else quotation.closing
    if kind == "double":
        marks = [index for index in range(start, end) if text[index] in DOUBLE_QUOTE_CHARS]
        return list(zip(marks[::2], marks[1::2], strict=False))
    roles = {index: role for index, role in single_quote_roles(text, frozenset(sentence_starts)).items() if start <= index < end}
    pairs: list[tuple[int, int]] = []
    for opening in (index for index, role in roles.items() if role is QuoteRole.OPENING):
        if pairs and opening <= pairs[-1][1]:
            continue
        closing = closing_single_quote(text, roles, opening)
        if closing is not None:
            pairs.append((opening, closing))
    return pairs


def _print_as(chars: list[str], index: int, kind: _Kind, role: QuoteRole) -> None:
    """Replace the mark at *index* by its counterpart in *kind*: straight for straight, and curly for anything else."""
    mark = chars[index]
    if mark in kind.usual:
        return
    if mark in _STRAIGHT_MARKS:
        chars[index] = kind.straight
    else:
        chars[index] = kind.opening if role is QuoteRole.OPENING else kind.closing
