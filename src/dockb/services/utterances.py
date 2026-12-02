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
from dockb.models.utterance import SpeakerEdge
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


@dataclass(frozen=True)
class SpeakerChoice:
    """The speaker a reader takes from an utterance's verdicts, with the evidence beside it."""

    speaker: SpeakerEdge | None
    superseded_manual: SpeakerEdge | None
    other_verdicts: tuple[SpeakerEdge, ...]
    disputed: bool
    dispute_reason: str | None


_METHOD_RANK = {"manual": 0, "model": 1, "name": 3, "pronoun": 4, "gender": 4, "unresolved": 5}
_SUPERSEDED_MANUAL_RANK = 2


def _rank(edge: SpeakerEdge) -> int:
    if edge.method == "manual" and edge.superseded:
        return _SUPERSEDED_MANUAL_RANK
    return _METHOD_RANK.get(edge.method, len(_METHOD_RANK))


def choose_speaker(edges: Sequence[SpeakerEdge]) -> SpeakerChoice:
    """Choose the speaker by method order and work out whether the model disputes it."""
    ordered = sorted(edges, key=_rank)
    speaker = ordered[0] if ordered else None
    superseded_manual = next((edge for edge in ordered if _rank(edge) == _SUPERSEDED_MANUAL_RANK), None)
    other_verdicts = tuple(edge for edge in ordered[1:] if edge is not superseded_manual)

    model = next((edge for edge in ordered if edge.method == "model"), None)
    challenged = [edge for edge in ordered if edge.method == "name" or (edge.method == "manual" and not edge.superseded)]
    disputed = model is not None and any(edge.character_id != model.character_id for edge in challenged)
    return SpeakerChoice(
        speaker=speaker,
        superseded_manual=superseded_manual,
        other_verdicts=other_verdicts,
        disputed=disputed,
        dispute_reason=(model.reason or None) if disputed and model is not None else None,
    )
