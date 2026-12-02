"""The dialogue pass that fixes quotes and stamps speakers after a chapter save."""

from __future__ import annotations

import logging
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from dockb.services.dialogue import DialogueSpan, QuoteCorrection, find_dialogue, token_quote_fixes, token_spans
from dockb.services.speakers import UNRESOLVED_ID, SpeakerVerdict, find_speakers
from dockb.services.utterances import ManualVerdict, Utterance, build_utterances, resolve_manual_speakers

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
    result = find_dialogue(texts)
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
    return {"character_id": verdict.character_id, "superseded": verdict.superseded, "text_changed": verdict.text_changed}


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
