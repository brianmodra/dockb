"""Finds the lines of a document that count towards its characters' voices, and has the model score them.

`README_voice.md` specifies both.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Collection, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from statistics import median
from typing import Any

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.models.utterance import UNRESOLVED_CHARACTER_ID, PlacedUtterance
from dockb.repositories.voice_repository import VoiceRepository
from dockb.services.mentions import openai_complete
from dockb.services.model_settings import model_setting
from dockb.services.openai_usage import UsageContext
from dockb.services.utterances import choose_speaker
from dockb.services.voice_qualities import BLUNT_PROMPT, WORDING_PROMPT, lines_question, read_blunt_scores, read_wording_scores, scored_with

logger = logging.getLogger(__name__)

_LOWEST_CONFIDENCE = 0.75
_FEWEST_WORDS = 4
_LONGEST_LINE = 2_000
_LINES_PER_CALL = 60
_CALLS_AT_ONCE = 4
_LINES_PER_GROUP = _LINES_PER_CALL * _CALLS_AT_ONCE
_TIMEOUT_SECONDS = 300.0


@dataclass(frozen=True)
class SpokenLine:
    """A line of dialogue whose speaker is known with confidence."""

    utterance_id: str
    text: str
    chapter_id: str
    paragraph_id: str
    speaker_id: str
    speaker_title: str


_OnProgress = Callable[[int, int], Any]
_Reader = Callable[[str, int], Sequence[Any]]
_Ask = Callable[[str, _Reader, Sequence[SpokenLine]], dict[str, Any]]


def voice_model() -> str:
    """The model that scores lines."""
    return model_setting("DOCKB_VOICE_MODEL", "gpt-6-luna")


def spoken_lines(utterances: Iterable[PlacedUtterance], *, manuscript_chapter_ids: Collection[str]) -> list[SpokenLine]:
    """The *utterances* of the manuscript chapters that count towards their speakers' voices, in the same order."""
    lines = []
    for utterance in utterances:
        record = utterance.record
        speaker = choose_speaker(record.edges).speaker
        if (
            speaker is not None
            and speaker.character_id != UNRESOLVED_CHARACTER_ID
            and speaker.confidence >= _LOWEST_CONFIDENCE
            and utterance.chapter_id in manuscript_chapter_ids
            and len(record.text.split()) >= _FEWEST_WORDS
        ):
            lines.append(
                SpokenLine(
                    utterance_id=record.id,
                    text=record.text,
                    chapter_id=utterance.chapter_id,
                    paragraph_id=record.paragraph_id,
                    speaker_id=speaker.character_id,
                    speaker_title=speaker.title or "",
                )
            )
    return lines


class VoiceScorer:  # pylint: disable=too-few-public-methods
    """Scores the lines of a document that have no scores yet."""

    def __init__(self, voice_repo: VoiceRepository, *, complete: Callable[..., str] = openai_complete) -> None:
        self._voice_repo = voice_repo
        self._complete = complete

    def score(
        self, document_id: str, lines: Sequence[SpokenLine], *, owner: str, on_progress: _OnProgress = lambda done, total: None
    ) -> int:
        """Score those of *lines* that lack scores, and count the stored.

        *on_progress* hears how many lines have been dealt with, and of how many, at the start and after each group.
        """
        model = voice_model()
        provenance = scored_with(model)
        known = self._voice_repo.scores(document_id, owner=owner, scored_with=provenance)
        unscored = [line for line in lines if line.utterance_id not in known]
        ask = partial(self._ask, model, UsageContext(account_id=owner, purpose=UsagePurpose.VOICE, document_id=document_id))
        stored = done = 0
        on_progress(done, len(unscored))
        for group in _parts(_shuffled(unscored, "group"), _LINES_PER_GROUP):
            scores = _score_group(group, ask)
            if scores:
                stored += self._voice_repo.store_scores(document_id, scores, owner=owner, scored_with=provenance)
            done += len(group)
            on_progress(done, len(unscored))
        return stored

    def _ask(self, model: str, usage: UsageContext, prompt: str, read: _Reader, lines: Sequence[SpokenLine]) -> dict[str, Any]:
        """What the model answers about each of *lines*, asked once more about those it gave no usable answer for."""
        answers: dict[str, Any] = {}
        for _ in range(2):
            left = [line for line in lines if line.utterance_id not in answers]
            if not left:
                break
            try:
                reply = self._complete(
                    lines_question([line.text[:_LONGEST_LINE] for line in left]),
                    usage_context=usage,
                    model=model,
                    instructions=prompt,
                    timeout_seconds=_TIMEOUT_SECONDS,
                )
            except (RuntimeError, ValueError) as exc:
                logger.warning("An answer about the voices of document %s was unusable: %s", usage.document_id, exc)
                continue
            found = read(reply, len(left))
            answers |= {line.utterance_id: answer for line, answer in zip(left, found, strict=True) if answer is not None}
        return answers


def _score_group(group: Sequence[SpokenLine], ask: _Ask) -> dict[str, list[int]]:
    """Every score of each line of *group* that the model gave all of them for."""
    wording = _ask_in_batches(partial(ask, WORDING_PROMPT, read_wording_scores), _shuffled(group, "wording"))
    ask_blunt = partial(ask, BLUNT_PROMPT, read_blunt_scores)
    first = _ask_in_batches(ask_blunt, _shuffled(group, "blunt 1"))
    # In trials no line that first scored 0 ever reached 3, so asking again about those would change nothing.
    perhaps_blunt = [line for line in group if first.get(line.utterance_id)]
    second, third = (_ask_in_batches(ask_blunt, _shuffled(perhaps_blunt, name)) for name in ("blunt 2", "blunt 3"))
    scores = {}
    for line in group:
        key = line.utterance_id
        blunt = [0] if first.get(key) == 0 else [asking[key] for asking in (first, second, third) if key in asking]
        if key in wording and (blunt == [0] or len(blunt) == 3):
            scores[key] = [*wording[key], int(median(blunt))]
    return scores


def _ask_in_batches(ask: Callable[[Sequence[SpokenLine]], dict[str, Any]], lines: Sequence[SpokenLine]) -> dict[str, Any]:
    answers: dict[str, Any] = {}
    with ThreadPoolExecutor(_CALLS_AT_ONCE) as pool:
        for part in pool.map(ask, _parts(lines, _LINES_PER_CALL)):
            answers |= part
    return answers


def _parts(lines: Sequence[SpokenLine], length: int) -> list[Sequence[SpokenLine]]:
    return [lines[start : start + length] for start in range(0, len(lines), length)]


def _shuffled(lines: Iterable[SpokenLine], round_name: str) -> list[SpokenLine]:
    """*lines* in an order unrelated to the book, which is the same every time for the same round."""
    return sorted(lines, key=lambda line: hashlib.sha256(f"{round_name}:{line.utterance_id}".encode()).digest())
