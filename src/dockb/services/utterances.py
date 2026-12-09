"""Utterances: the logical quotes of a chapter, each addressed independently of sentence ids.

An utterance is one dialogue group from ``find_dialogue``. It belongs to the
paragraph where it starts, and its id is built from that paragraph's id and the
quote's own words, because any change to a paragraph splits its sentences
afresh with new ids. The design is specified in ``README_utterances.md``.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from dockb.infrastructure.markdown.writer import SpeakerMark
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.utterance import UNRESOLVED_CHARACTER_ID, SpeakerEdge, UtteranceRecord
from dockb.services.dialogue import DialogueSpan, token_spans
from dockb.services.ellipses import ELLIPSIS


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
        digest = _digest(text)
        repeats[(paragraph_id, digest)] += 1
        utterances.append(
            Utterance(
                id=f"{paragraph_id}:{digest[:12]}:{repeats[(paragraph_id, digest)]}",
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
    """The quote's words hashed with each ellipsis as three full stops, so tidying one leaves the quote the same quote."""
    return hashlib.sha256(text.replace(ELLIPSIS, "...").encode("utf-8")).hexdigest()


def _utterance_text(sentences: list[list[Sentence]], group_spans: list[DialogueSpan]) -> str:
    """The quote's words: each sentence's part trimmed, and the parts joined by a space.

    A sentence's last token may store no whitespace after it, so the space
    between sentences comes from this join.
    """
    parts: dict[tuple[int, int], str] = {}
    for span in group_spans:
        fragment = sentences[span.paragraph][span.sentence].get_text()[span.start : span.end]
        key = (span.paragraph, span.sentence)
        parts[key] = parts.get(key, "") + fragment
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


def choose_speaker(edges: Sequence[SpeakerEdge]) -> SpeakerChoice:
    """Choose the speaker by method order and work out whether the model disputes it.

    A ``manual`` edge is superseded when its words have changed since the
    correction and the model's edge on the same utterance overrides it. The
    writer's decision that no character has the quote is never superseded or disputed.
    """
    speaker_withheld = any(edge.withholds_speaker for edge in edges)
    model = next((edge for edge in edges if edge.method == "model"), None)
    overridden = model is not None and model.overrides_manual and not speaker_withheld

    def is_superseded(edge: SpeakerEdge) -> bool:
        return edge.method == "manual" and edge.text_changed and overridden

    def rank(edge: SpeakerEdge) -> int:
        if is_superseded(edge):
            return _SUPERSEDED_MANUAL_RANK
        return _METHOD_RANK.get(edge.method, len(_METHOD_RANK))

    ordered = sorted(edges, key=rank)
    speaker = ordered[0] if ordered else None
    superseded_manual = next((edge for edge in ordered if is_superseded(edge)), None)
    other_verdicts = tuple(edge for edge in ordered[1:] if edge is not superseded_manual)

    challenged = [edge for edge in ordered if edge.method == "name" or (edge.method == "manual" and not is_superseded(edge))]
    disputed = model is not None and not speaker_withheld and any(edge.character_id != model.character_id for edge in challenged)
    return SpeakerChoice(
        speaker=speaker,
        superseded_manual=superseded_manual,
        other_verdicts=other_verdicts,
        disputed=disputed,
        dispute_reason=(model.reason or None) if disputed and model is not None else None,
    )


NOT_DIALOGUE_TITLE = "-"
UNKNOWN_SPEAKER_TITLE = "?"
_ENTRY = re.compile(r"(?P<ordinal>[1-9][0-9]*):(?P<title>.+)@(?P<hash>[0-9a-f]{4})")


@dataclass(frozen=True)
class SpeakerEntry:
    """One parsed ``data-speakers`` entry: ``ordinal:Title@hash``."""

    ordinal: int
    title: str
    text_hash: str


@dataclass(frozen=True)
class ManualVerdict:
    """A manual correction applied to one utterance."""

    character_id: str
    text_changed: bool
    speaker_unknown: bool = False


def parse_speaker_entry(entry: str) -> SpeakerEntry | None:
    """The parts of one ``data-speakers`` entry, or None when it does not parse."""
    match = _ENTRY.fullmatch(entry)
    if match is None:
        return None
    return SpeakerEntry(
        ordinal=int(match["ordinal"]),
        title=match["title"],
        text_hash=match["hash"],
    )


def resolve_manual_speakers(
    paragraphs: Sequence[Paragraph],
    utterances: Sequence[Utterance],
    character_ids_by_title: Mapping[str, str],
) -> dict[str, ManualVerdict]:
    """Each paragraph's manual corrections, keyed by the utterance id each one applies to.

    *character_ids_by_title* maps lower-cased character titles to character ids.
    """
    by_paragraph: dict[str, list[Utterance]] = {}
    for utterance in utterances:
        by_paragraph.setdefault(utterance.paragraph_id, []).append(utterance)

    verdicts: dict[str, ManualVerdict] = {}
    for paragraph in paragraphs:
        entries = [entry for entry in map(parse_speaker_entry, paragraph.manual_speakers) if entry is not None]
        verdicts.update(_resolve_paragraph(entries, by_paragraph.get(paragraph.id, []), character_ids_by_title))
    return verdicts


def _resolve_paragraph(
    entries: list[SpeakerEntry],
    utterances: list[Utterance],
    character_ids_by_title: Mapping[str, str],
) -> dict[str, ManualVerdict]:
    """One paragraph's entries resolved: current ones first, so re-homing can see which ordinals they hold."""
    by_ordinal = {utterance.ordinal: utterance for utterance in utterances}
    current_ordinals = {
        entry.ordinal for entry in entries if entry.ordinal in by_ordinal and by_ordinal[entry.ordinal].text_hash == entry.text_hash
    }

    resolved: dict[str, tuple[bool, ManualVerdict]] = {}
    for entry in entries:
        speaker_unknown = entry.title == UNKNOWN_SPEAKER_TITLE
        speaker_withheld = speaker_unknown or entry.title == NOT_DIALOGUE_TITLE
        character_id = UNRESOLVED_CHARACTER_ID if speaker_withheld else character_ids_by_title.get(entry.title.lower())
        target = _target(entry, by_ordinal, utterances, current_ordinals)
        if character_id is None or target is None:
            continue
        utterance, text_changed = target
        held = resolved.get(utterance.id)
        if held is not None and not held[0] and text_changed:
            continue
        resolved[utterance.id] = (not text_changed, ManualVerdict(character_id, text_changed, speaker_unknown))
    return {utterance_id: verdict for utterance_id, (_, verdict) in resolved.items()}


def _target(
    entry: SpeakerEntry,
    by_ordinal: Mapping[int, Utterance],
    utterances: list[Utterance],
    current_ordinals: set[int],
) -> tuple[Utterance, bool] | None:
    """The utterance *entry* applies to, and whether its words have changed since the correction."""
    own = by_ordinal.get(entry.ordinal)
    if own is not None and own.text_hash == entry.text_hash:
        return own, False
    matching = [utterance for utterance in utterances if utterance.text_hash == entry.text_hash]
    if len(matching) == 1 and matching[0].ordinal not in current_ordinals:
        return matching[0], False
    if own is not None:
        return own, True
    return None


def speaker_marks(records: Sequence[UtteranceRecord], tokens_by_utterance: Mapping[str, Sequence[str]]) -> dict[str, SpeakerMark]:
    """Each quoted token's id mapped to the speaker span it is written in.

    The title is the chosen speaker's, and empty when that speaker is
    unresolved or the utterance has no verdict.
    """
    marks: dict[str, SpeakerMark] = {}
    for record in records:
        speaker = choose_speaker(record.edges).speaker
        mark = SpeakerMark(title=(speaker.title or "") if speaker is not None else "", utterance_id=record.id)
        for token_id in tokens_by_utterance.get(record.id, ()):
            marks[token_id] = mark
    return marks


def spoken_by_chapter(utterances_by_chapter: Mapping[str, Sequence[UtteranceRecord]]) -> dict[str, list[str]]:
    """Each chapter id mapped to the sorted ids of the characters chosen as the speaker of at least one of its utterances.

    The chosen speaker is the one the editor's speaker span shows, so a chapter
    is listed under a character exactly when one of its quotes is shown as theirs.
    """
    spoken: dict[str, list[str]] = {}
    for chapter_id, records in utterances_by_chapter.items():
        speakers = (choose_speaker(record.edges).speaker for record in records)
        spoken[chapter_id] = sorted({speaker.character_id for speaker in speakers if speaker is not None and speaker.title is not None})
    return spoken


def speaker_markup(chapter_id: str, *, owner: str, sentence_repo: Any) -> dict[str, SpeakerMark]:
    """The chapter's quoted token ids mapped to their speaker spans, read from its stored utterances."""
    if sentence_repo is None:
        return {}
    return speaker_marks(
        sentence_repo.list_utterances(chapter_id, owner=owner),
        sentence_repo.utterance_tokens(chapter_id, owner=owner),
    )


def utterance_view(record: UtteranceRecord) -> dict[str, Any]:
    """The speaker dialog's view of one stored utterance: its chosen speaker and the evidence beside it."""
    choice = choose_speaker(record.edges)
    superseded = choice.superseded_manual
    return {
        "id": record.id,
        "paragraph_id": record.paragraph_id,
        "ordinal": record.ordinal,
        "text": record.text,
        "text_hash": record.text_hash,
        "speaker": None if choice.speaker is None else _verdict_view(choice.speaker),
        "superseded_manual": None if superseded is None else {"character_id": superseded.character_id, "title": superseded.title},
        "other_verdicts": [_verdict_view(edge) for edge in choice.other_verdicts],
        "disputed": choice.disputed,
        "dispute_reason": choice.dispute_reason,
    }


def _verdict_view(edge: SpeakerEdge) -> dict[str, Any]:
    """One verdict as the dialog shows it; the optional fields appear only when set."""
    view: dict[str, Any] = {
        "character_id": edge.character_id,
        "title": edge.title,
        "method": edge.method,
        "confidence": edge.confidence,
    }
    if edge.reference:
        view["reference"] = edge.reference
    if edge.overrides_manual:
        view["overrides_manual"] = True
    if edge.reason:
        view["reason"] = edge.reason
    if edge.speaker_unknown:
        view["speaker_unknown"] = True
    return view
