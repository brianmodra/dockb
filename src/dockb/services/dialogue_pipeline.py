"""The dialogue pass that fixes quotes and stamps speakers after a chapter save."""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from dockb.infrastructure.markdown.writer import SpeakerMark
from dockb.models.chapter import Chapter
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.services.dialogue import DialogueSpan, QuoteCorrection, find_dialogue, token_quote_fixes, token_spans
from dockb.services.speakers import UNRESOLVED_ID, SpeakerVerdict, find_speakers
from dockb.services.utterances import ManualVerdict, Utterance, build_utterances, resolve_manual_speakers, speaker_marks, speaker_markup

logger = logging.getLogger(__name__)


def evaluate_chapter_dialogue(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    chapter_id: str,
    *,
    owner: str,
    chapter_repo: Any,
    sentence_repo: Any,
    cancel: threading.Event | None = None,
) -> None:
    """Run one dialogue pass over a chapter's sentences that need checking."""
    document_id = chapter_repo.find_document_id(chapter_id, owner)
    if document_id is None or (cancel is not None and cancel.is_set()):
        return
    chapter = chapter_repo.load(chapter_id, owner)
    if chapter is None:
        return

    paragraphs = [list(paragraph.sentences) for paragraph in chapter.paragraphs]
    pending = {
        (paragraph_index, sentence_index)
        for paragraph_index, paragraph in enumerate(paragraphs)
        for sentence_index, sentence in enumerate(paragraph)
        if not sentence.dialogue_checked_at
    }
    if not pending or (cancel is not None and cancel.is_set()):
        return

    texts = [[sentence.get_text() for sentence in paragraph] for paragraph in paragraphs]
    result = find_dialogue(texts, chapter_repo.find_dialogue_quotes(chapter_id, owner))
    characters = chapter_repo.list_characters(document_id, owner)
    verdicts = find_speakers(
        paragraphs,
        result.spans,
        characters,
        chapter_repo=chapter_repo,
        document_id=document_id,
        owner=owner,
    )
    if cancel is not None and cancel.is_set():
        return

    checked_at = datetime.now(timezone.utc).isoformat()
    spans_by_sentence: dict[tuple[int, int], list[DialogueSpan]] = {}
    for span in result.spans:
        spans_by_sentence.setdefault((span.paragraph, span.sentence), []).append(span)
    corrections_by_sentence: dict[tuple[int, int], list[QuoteCorrection]] = {}
    for correction in result.corrections:
        corrections_by_sentence.setdefault((correction.paragraph, correction.sentence), []).append(correction)

    stamps: list[dict[str, Any]] = []
    for key in sorted(pending):
        paragraph_index, sentence_index = key
        sentence = paragraphs[paragraph_index][sentence_index]
        token_pairs = [(token.text, token.trailing_ws) for token in sentence.tokens]
        spans = token_spans(token_pairs, spans_by_sentence.get(key, []))
        fixes = token_quote_fixes(token_pairs, corrections_by_sentence.get(key, []))
        start_token, end_token = spans[0] if spans else (-1, -1)
        stamps.append(
            {
                "sentence_id": sentence.id,
                "is_dialogue": bool(spans),
                "start_token": start_token,
                "end_token": end_token,
                "spans": spans,
                "checked_at": checked_at,
                "tokens": [
                    {"id": token.id, "text": fixes[index][0], "trailing_ws": fixes[index][1]}
                    for index, token in enumerate(sentence.tokens)
                    if index in fixes
                ],
            }
        )

    utterances = build_utterances(chapter.paragraphs, result.spans)
    character_ids_by_title = {character.title.lower(): character.id for character in characters}
    manual = resolve_manual_speakers(chapter.paragraphs, utterances, character_ids_by_title)
    rows = utterance_rows(utterances, verdicts, manual, checked_at)
    sentence_repo.stamp_dialogue(stamps, owner=owner)
    sentence_repo.write_utterances(chapter_id, rows, owner=owner)
    logger.debug("Dialogue pass for chapter '%s': %d sentences, %d utterances", chapter_id, len(stamps), len(rows))


def expected_speaker_marks(
    chapter: Chapter, document_id: str, *, owner: str, chapter_repo: Any, sentence_repo: Any
) -> dict[str, SpeakerMark]:
    """The speaker marks *chapter*'s quotes will have once the dialogue pass has run, keyed by token id.

    Nothing is written, so a save can answer with its quotes marked and leave
    the pass itself to the background. A quote keeps the model's stored speaker,
    because the pass leaves that verdict alone. The stored marks stand where the
    pass will do nothing: in a chapter with no new sentence, and in a character
    chapter, whose saves schedule no pass of their own.
    """
    if chapter.category == "Character" or all(sentence.dialogue_checked_at for p in chapter.paragraphs for sentence in p.sentences):
        return speaker_markup(chapter.id, owner=owner, sentence_repo=sentence_repo)
    paragraphs = list(chapter.paragraphs)
    sentences = [list(paragraph.sentences) for paragraph in paragraphs]
    spans = find_dialogue(
        [[sentence.get_text() for sentence in group] for group in sentences], chapter_repo.find_dialogue_quotes(chapter.id, owner)
    ).spans
    if not spans:
        return {}
    characters = chapter_repo.list_characters(document_id, owner)
    verdicts = find_speakers(sentences, spans, characters, chapter_repo=chapter_repo, document_id=document_id, owner=owner)
    utterances = build_utterances(paragraphs, spans)
    manual = resolve_manual_speakers(paragraphs, utterances, {character.title.lower(): character.id for character in characters})
    titles = {character.id: character.title for character in characters}
    model_edges = {
        record.id: [edge for edge in record.edges if edge.method == "model"]
        for record in sentence_repo.list_utterances(chapter.id, owner=owner)
    }
    records = [
        _expected_record(row, titles, model_edges.get(row["id"], [])) for row in utterance_rows(utterances, verdicts, manual, checked_at="")
    ]
    return speaker_marks(records, _token_ids(chapter, utterances))


def _expected_record(row: Mapping[str, Any], titles: Mapping[str, str], model_edges: Sequence[SpeakerEdge]) -> UtteranceRecord:
    """The utterance that writing *row* would store, with the model's verdicts it already has."""
    speaker, manual = row["speaker"], row["manual"]
    edges = [*model_edges, SpeakerEdge(title=titles.get(speaker["character_id"]), **speaker)]
    if manual is not None:
        edges.append(SpeakerEdge(title=titles.get(manual["character_id"]), method="manual", confidence=1.0, **manual))
    return UtteranceRecord(
        id=row["id"],
        paragraph_id=row["paragraph_id"],
        ordinal=row["ordinal"],
        text=row["text"],
        text_hash=row["text_hash"],
        edges=tuple(edges),
    )


def _token_ids(chapter: Chapter, utterances: Sequence[Utterance]) -> dict[str, list[str]]:
    """Each utterance id mapped to the ids of the tokens its spans cover."""
    tokens = {sentence.id: list(sentence.tokens) for paragraph in chapter.paragraphs for sentence in paragraph.sentences}
    return {
        utterance.id: [token.id for span in utterance.spans for token in tokens[span.sentence_id][span.start_token : span.end_token + 1]]
        for utterance in utterances
    }


def utterance_rows(
    utterances: Sequence[Utterance],
    verdicts: Sequence[SpeakerVerdict],
    manual: Mapping[str, ManualVerdict],
    checked_at: str,
) -> list[dict[str, Any]]:
    """The rows ``SentenceRepository.write_utterances`` takes: each utterance with its speakers.

    A row carries its group's deterministic speaker and, from *manual*, the
    correction that applies to the utterance, if any.
    """
    verdict_by_group = {verdict.group: verdict for verdict in verdicts}
    return [
        {
            "id": utterance.id,
            "paragraph_id": utterance.paragraph_id,
            "ordinal": utterance.ordinal,
            "text": utterance.text,
            "text_hash": utterance.text_hash,
            "checked_at": checked_at,
            "spans": [
                {"sentence_id": span.sentence_id, "start_token": span.start_token, "end_token": span.end_token} for span in utterance.spans
            ],
            "speaker": _speaker(verdict_by_group.get(utterance.group)),
            "manual": _manual(manual.get(utterance.id)),
        }
        for utterance in utterances
    ]


def _manual(verdict: ManualVerdict | None) -> dict[str, Any] | None:
    if verdict is None:
        return None
    return {"character_id": verdict.character_id, "text_changed": verdict.text_changed, "speaker_unknown": verdict.speaker_unknown}


def _speaker(verdict: SpeakerVerdict | None) -> dict[str, Any]:
    """The deterministic speaker of one row; a group without a verdict is unresolved."""
    if verdict is None:
        return {"character_id": UNRESOLVED_ID, "method": "unresolved", "confidence": 0.0, "reference": ""}
    return {
        "character_id": verdict.character_id,
        "method": verdict.method,
        "confidence": verdict.confidence,
        "reference": verdict.reference,
    }
