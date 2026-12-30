"""Analyses how characters speak when the writer asks, and answers what is known about their voices.

`README_voice.md` specifies both.
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from typing import Any

from dockb.repositories.voice_repository import VoiceRepository
from dockb.services.ai_chat import MissingApiKeyError
from dockb.services.mentions_scheduler import start_thread
from dockb.services.structured_attribution import has_model_key
from dockb.services.voice_profiles import CastVoices, ScoredLine, WaveringLine
from dockb.services.voice_qualities import scored_with
from dockb.services.voice_scoring import SpokenLine, VoiceScorer, spoken_lines, voice_model

logger = logging.getLogger(__name__)


class VoiceNotFoundError(LookupError):
    """The account has no such document, or the document has no such character."""


class VoiceAnalysisRunningError(RuntimeError):
    """The account already has an analysis running."""


@dataclass(frozen=True)
class CharacterVoice:
    """How one analysed character speaks."""

    character_id: str
    title: str
    description: str
    analysed_at: datetime
    unscored_lines: int
    wavering: list[WaveringLine]


@dataclass
class AnalysisProgress:
    """How many of an analysis's lines have been dealt with."""

    state: str = "running"
    done: int = 0
    total: int = 0


@dataclass(frozen=True)
class _Analysis:
    document_id: str
    progress: AnalysisProgress = field(default_factory=AnalysisProgress)


class VoiceAnalysis:
    """Runs one analysis at a time for each account."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        *,
        voice_repo: VoiceRepository,
        chapter_repo: Any,
        sentence_repo: Any,
        scorer: VoiceScorer,
        run_in_background: Callable[[Callable[[], None]], None] = start_thread,
    ) -> None:
        self._voice_repo = voice_repo
        self._chapter_repo = chapter_repo
        self._sentence_repo = sentence_repo
        self._scorer = scorer
        self._run_in_background = run_in_background
        self._latest: dict[str, _Analysis] = {}
        self._guard = threading.Lock()

    def start(self, document_id: str, character_id: str | None, *, owner: str) -> None:
        """Start analysing the character of *owner*'s document, or every character, in the background."""
        self._characters(document_id, character_id, owner)
        if not has_model_key():
            raise MissingApiKeyError("OPENAI_API_KEY is not set")
        analysis = _Analysis(document_id)
        with self._guard:
            latest = self._latest.get(owner)
            if latest is not None and latest.progress.state == "running":
                raise VoiceAnalysisRunningError
            self._latest[owner] = analysis
        self._run_in_background(partial(self._run, analysis, character_id, owner))

    def progress(self, document_id: str, *, owner: str) -> AnalysisProgress:
        """How far the latest analysis of *owner*'s document has got."""
        latest = self._latest.get(owner)
        return latest.progress if latest is not None and latest.document_id == document_id else AnalysisProgress("none")

    def voices(self, document_id: str, character_id: str | None, *, owner: str) -> list[CharacterVoice]:
        """The voices of the analysed characters of *owner*'s document, or of the one named."""
        characters = self._characters(document_id, character_id, owner)
        analysed_at = self._voice_repo.analysed_at(document_id, owner=owner)
        if not characters.keys() & analysed_at.keys():
            return []
        lines = self._lines(document_id, owner)
        known = self._voice_repo.scores(document_id, owner=owner, scored_with=scored_with(voice_model()))
        cast = CastVoices(ScoredLine(line, known[line.utterance_id]) for line in lines if line.utterance_id in known)
        unscored = Counter(line.speaker_id for line in lines if line.utterance_id not in known)
        return [
            CharacterVoice(
                character_id=speaker_id,
                title=title,
                description=cast.describe(speaker_id, title),
                analysed_at=analysed_at[speaker_id],
                unscored_lines=unscored[speaker_id],
                wavering=cast.wavering_lines(speaker_id),
            )
            for speaker_id, title in characters.items()
            if speaker_id in analysed_at
        ]

    def analyse_saved_chapter(self, document_id: str, chapter_id: str, *, owner: str) -> None:
        """Score the new and changed lines of *owner*'s chapter, for the characters who were analysed before."""
        if not has_model_key():
            return
        analysed_at = self._voice_repo.analysed_at(document_id, owner=owner)
        lines = [line for line in self._lines(document_id, owner) if line.speaker_id in analysed_at]
        if not self._scorer.score(document_id, [line for line in lines if line.chapter_id == chapter_id], owner=owner):
            return
        known = self._voice_repo.scores(document_id, owner=owner, scored_with=scored_with(voice_model()))
        behind = {line.speaker_id for line in lines if line.utterance_id not in known}
        up_to_date = {line.speaker_id for line in lines if line.chapter_id == chapter_id} - behind
        self._voice_repo.mark_analysed(document_id, sorted(up_to_date), owner=owner, analysed_at=datetime.now(timezone.utc))

    def _run(self, analysis: _Analysis, character_id: str | None, owner: str) -> None:
        progress, document_id = analysis.progress, analysis.document_id

        def count(done: int, total: int) -> None:
            progress.done, progress.total = done, total

        try:
            lines = [line for line in self._lines(document_id, owner) if character_id in (None, line.speaker_id)]
            self._scorer.score(document_id, lines, owner=owner, on_progress=count)
            known = self._voice_repo.scores(document_id, owner=owner, scored_with=scored_with(voice_model()))
            analysed = {line.speaker_id for line in lines if line.utterance_id in known}
            if character_id is not None and not lines:
                analysed = {character_id}
            self._voice_repo.mark_analysed(document_id, sorted(analysed), owner=owner, analysed_at=datetime.now(timezone.utc))
            progress.state = "finished"
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("The voice analysis of document %s failed", document_id)
            progress.state = "failed"

    def _characters(self, document_id: str, character_id: str | None, owner: str) -> dict[str, str]:
        """The title of each character of *owner*'s document, or of the one named, by id."""
        chapters = self._chapter_repo.list_by_document(document_id, owner)
        characters = {str(chapter["id"]): str(chapter["title"]) for chapter in chapters if chapter["category"] == "Character"}
        if not chapters or (character_id is not None and character_id not in characters):
            raise VoiceNotFoundError
        return characters if character_id is None else {character_id: characters[character_id]}

    def _lines(self, document_id: str, owner: str) -> list[SpokenLine]:
        chapters = self._chapter_repo.list_by_document(document_id, owner)
        manuscript = {str(chapter["id"]) for chapter in chapters if chapter["category"] != "Character"}
        return spoken_lines(self._sentence_repo.list_placed_utterances(document_id, owner=owner), manuscript_chapter_ids=manuscript)
