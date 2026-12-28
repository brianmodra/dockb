"""The word frequency report as the editor receives it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from itertools import groupby
from typing import Any

from dockb.models.chapter import Chapter
from dockb.repositories.chapter_repository import SentenceTokens
from dockb.services.name_frequency import count_names, mark_names
from dockb.services.word_frequency import FrequencyToken, Word, count_close_repeats, count_phrases, read_words


def word_frequency_report(sentences: Sequence[SentenceTokens], characters: Sequence[Chapter]) -> dict[str, Any]:
    """The names, the phrases in lists of one to five words, and the words repeated close together, of *sentences*.

    The sentences are in reading order.
    """
    words = [read_words([_frequency_token(*token) for token in sentence.tokens]) for sentence in sentences]
    mark_names(words, characters)
    return {
        "names": [asdict(row) for row in count_names(words, characters)],
        "phrases": [[asdict(entry) for entry in entries] for _size, entries in sorted(count_phrases(words).items())],
        "close_repeats": [asdict(entry) for entry in count_close_repeats(_paragraphs_by_chapter(sentences, words))],
    }


def _paragraphs_by_chapter(sentences: Sequence[SentenceTokens], words: Sequence[list[Word]]) -> list[list[list[Word]]]:
    """*words*, which holds the words of each of *sentences*, gathered into paragraphs and those into chapters."""
    placed = list(zip(sentences, words, strict=True))
    return [
        [
            [word for _sentence, sentence_words in paragraph for word in sentence_words]
            for _paragraph_id, paragraph in groupby(chapter, key=lambda pair: pair[0].paragraph_id)
        ]
        for _chapter_id, chapter in groupby(placed, key=lambda pair: pair[0].chapter_id)
    ]


def _frequency_token(text: str | None, trailing_ws: str | None, pos: str | None, character_id: str | None) -> FrequencyToken:
    return FrequencyToken(text or "", trailing_ws or "", pos or "", character_id)
