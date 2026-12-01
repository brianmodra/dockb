"""Utterances: the logical quotes of a chapter, each addressed independently of sentence ids.

An utterance is one dialogue group from ``find_dialogue``. It belongs to the
paragraph where it starts, and its id is built from that paragraph's id and the
quote's own words, because any change to a paragraph splits its sentences
afresh with new ids. The design is specified in ``README_utterances.md``.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.services.dialogue import DialogueSpan, token_spans


@dataclass(frozen=True)
class UtteranceSpan:
    """The inclusive token range one utterance covers inside one sentence."""

    sentence_id: str
    start_token: int
    end_token: int


@dataclass(frozen=True)
class Utterance:
    """One logical quote, with the dialogue group it came from."""

    id: str
    paragraph_id: str
    ordinal: int
    text: str
    text_hash: str
    group: int
    spans: tuple[UtteranceSpan, ...]


def utterance_text_hash(text: str) -> str:
    """The four-hex-digit hash a manual correction records of a quote's words."""
    return _digest(text)[:4]


def build_utterances(paragraphs: Sequence[Paragraph], spans: Sequence[DialogueSpan]) -> list[Utterance]:
    """The chapter's utterances, in reading order, from the dialogue spans ``find_dialogue`` found.

    *spans* index into *paragraphs* and their sentences, with character offsets
    relative to each sentence's reconstructed text.
    """
    sentences = [list(paragraph.sentences) for paragraph in paragraphs]
    groups: dict[int, list[DialogueSpan]] = {}
    for span in sorted(spans, key=lambda span: (span.paragraph, span.sentence, span.start)):
        groups.setdefault(span.group, []).append(span)

    ordinals: Counter[str] = Counter()
    repeats: Counter[tuple[str, str]] = Counter()
    utterances: list[Utterance] = []
    for group, group_spans in groups.items():
        paragraph_id = paragraphs[group_spans[0].paragraph].id
        text = _utterance_text(sentences, group_spans)
        ordinals[paragraph_id] += 1
        repeats[(paragraph_id, text)] += 1
        utterances.append(
            Utterance(
                id=f"{paragraph_id}:{_digest(text)[:12]}:{repeats[(paragraph_id, text)]}",
                paragraph_id=paragraph_id,
                ordinal=ordinals[paragraph_id],
                text=text,
                text_hash=utterance_text_hash(text),
                group=group,
                spans=tuple(_token_spans(sentences, group_spans)),
            )
        )
    return utterances


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _utterance_text(sentences: list[list[Sentence]], group_spans: list[DialogueSpan]) -> str:
    """The quote's words: each paragraph's part trimmed, and the parts joined by a space."""
    parts: dict[int, str] = {}
    for span in group_spans:
        fragment = sentences[span.paragraph][span.sentence].get_text()[span.start : span.end]
        parts[span.paragraph] = parts.get(span.paragraph, "") + fragment
    return " ".join(part.strip() for part in parts.values() if part.strip())


def _token_spans(sentences: list[list[Sentence]], group_spans: list[DialogueSpan]) -> list[UtteranceSpan]:
    """Each fragment's token range, leaving out a fragment that holds only whitespace."""
    result: list[UtteranceSpan] = []
    for span in group_spans:
        sentence = sentences[span.paragraph][span.sentence]
        token_pairs = [(token.text, token.trailing_ws) for token in sentence.tokens]
        for start_token, end_token in token_spans(token_pairs, [span]):
            result.append(UtteranceSpan(sentence_id=sentence.id, start_token=start_token, end_token=end_token))
    return result
