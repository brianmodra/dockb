"""The word frequency report as the editor receives it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from dockb.models.chapter import Chapter
from dockb.services.name_frequency import count_names, mark_names
from dockb.services.word_frequency import FrequencyToken, count_phrases, read_words


def word_frequency_report(sentences: Sequence[Sequence[Sequence[Any]]], characters: Sequence[Chapter]) -> dict[str, Any]:
    """The names, and the phrases in lists of one to five words, of *sentences*.

    Each sentence holds its tokens as ``ChapterRepository.list_sentence_tokens`` reads them.
    """
    words = [read_words([_frequency_token(*token) for token in tokens]) for tokens in sentences]
    mark_names(words, characters)
    return {
        "names": [asdict(row) for row in count_names(words, characters)],
        "phrases": [[asdict(entry) for entry in entries] for _size, entries in sorted(count_phrases(words).items())],
    }


def _frequency_token(text: str | None, trailing_ws: str | None, pos: str | None, character_id: str | None) -> FrequencyToken:
    return FrequencyToken(text or "", trailing_ws or "", pos or "", character_id)
