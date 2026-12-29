"""Builds the passage index of a chapter, as `README_passage_search.md` specifies."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.repositories.passage_repository import ChapterParagraph, DescribedParagraph, DescribedPassage, EmbeddedText, PassageRepository
from dockb.services.embeddings import embed_texts
from dockb.services.mentions import openai_complete
from dockb.services.model_settings import model_setting
from dockb.services.openai_usage import UsageContext
from dockb.services.passage_descriptions import DESCRIBE_PROMPT, PassageDescription, RunParagraph, passage_question, read_passages

logger = logging.getLogger(__name__)

_MODEL_ENV_VAR = "DOCKB_PASSAGE_MODEL"
_DEFAULT_MODEL = "gpt-6-luna"
_KEY_ENV_VAR = "OPENAI_API_KEY"
_TIMEOUT_SECONDS = 300.0

# The descriptions have not been tried on longer runs.
_LONGEST_RUN = 20_000
_CONTEXT_PARAGRAPHS = 2
_LONGEST_CONTEXT_PARAGRAPH = 2_000


def passage_model() -> str:
    """The model that describes passages."""
    return model_setting(_MODEL_ENV_VAR, _DEFAULT_MODEL)


@dataclass(frozen=True)
class _Scope:
    """The chapter being indexed, and what is known about its characters."""

    chapter_id: str
    document_id: str
    owner: str
    point_of_view: str
    characters: dict[str, list[str]]

    def usage(self, purpose: UsagePurpose) -> UsageContext:
        """Under what a call for this chapter is recorded."""
        return UsageContext(account_id=self.owner, purpose=purpose, document_id=self.document_id, chapter_id=self.chapter_id)


class PassageIndexer:  # pylint: disable=too-few-public-methods
    """Describes and embeds the paragraphs of a chapter that no current passage covers."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        *,
        passage_repo: PassageRepository,
        chapter_repo: Any,
        mentions_repo: Any,
        complete: Callable[..., str] = openai_complete,
        embed: Callable[[Sequence[str], UsageContext], list[list[float]]] = embed_texts,
    ) -> None:
        self._passage_repo = passage_repo
        self._chapter_repo = chapter_repo
        self._mentions_repo = mentions_repo
        self._complete = complete
        self._embed = embed

    def index_chapter(self, chapter_id: str, *, owner: str) -> int:
        """Index what *owner*'s chapter still lacks, and count the passages stored.

        Each run is stored before the next is asked about, so a failed call loses nothing already paid for.
        """
        if not os.environ.get(_KEY_ENV_VAR, "").strip():
            return 0
        paragraphs = self._passage_repo.list_paragraphs(chapter_id, owner)
        runs = list(_uncovered_runs(paragraphs))
        if not runs:
            return 0
        scope = self._scope(chapter_id, owner)
        return 0 if scope is None else sum(self._index_run(scope, paragraphs, run) for run in runs)

    def _scope(self, chapter_id: str, owner: str) -> _Scope | None:
        context = self._chapter_repo.find_narrative_context(chapter_id, owner)
        if context is None:
            return None
        titles = {character.id: character.title for character in self._chapter_repo.list_characters(context["document_id"], owner)}
        mentions = self._mentions_repo.chapter_mentions(chapter_id, owner)
        return _Scope(
            chapter_id=chapter_id,
            document_id=context["document_id"],
            owner=owner,
            point_of_view=(context["pov_character"] or {}).get("title") or "",
            characters={paragraph_id: [titles[id] for id in ids if id in titles] for paragraph_id, ids in mentions.items()},
        )

    def _index_run(self, scope: _Scope, paragraphs: list[ChapterParagraph], positions: range) -> int:
        run = paragraphs[positions.start : positions.stop]
        sent = [RunParagraph(paragraph.text[:_LONGEST_RUN], scope.characters.get(paragraph.id, [])) for paragraph in run]
        before = paragraphs[max(0, positions.start - _CONTEXT_PARAGRAPHS) : positions.start]
        after = paragraphs[positions.stop : positions.stop + _CONTEXT_PARAGRAPHS]
        question = passage_question(sent, before=_context(before), after=_context(after), point_of_view=scope.point_of_view)
        model = passage_model()
        try:
            answer = self._complete(
                question,
                usage_context=scope.usage(UsagePurpose.PASSAGE_INDEX),
                model=model,
                instructions=DESCRIBE_PROMPT,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
            descriptions = read_passages(answer, sent)
        except (RuntimeError, ValueError) as exc:
            logger.warning("Paragraphs of chapter %s were left unindexed: %s", scope.chapter_id, exc)
            return 0
        return self._passage_repo.add_passages(scope.chapter_id, self._embedded(scope, run, descriptions, model), scope.owner)

    def _embedded(
        self, scope: _Scope, run: list[ChapterParagraph], descriptions: list[PassageDescription], model: str
    ) -> list[DescribedPassage]:
        texts = [paragraph.text for paragraph in run if paragraph.text.strip()]
        for description in descriptions:
            texts += [description.embedded_text(), *description.details]
        unique_texts = list(dict.fromkeys(texts))
        embedding_of = dict(zip(unique_texts, self._embed(unique_texts, scope.usage(UsagePurpose.PASSAGE_EMBEDDING)), strict=True))
        return [
            DescribedPassage(
                summary=description.summary,
                meaning=description.meaning,
                keywords=description.keywords,
                model=model,
                embedding=embedding_of[description.embedded_text()],
                details=[EmbeddedText(detail, embedding_of[detail]) for detail in description.details],
                paragraphs=[
                    DescribedParagraph(paragraph.id, paragraph.text, embedding_of.get(paragraph.text))
                    for paragraph in run[description.start : description.end]
                ],
            )
            for description in descriptions
        ]


def _uncovered_runs(paragraphs: list[ChapterParagraph]) -> Iterator[range]:
    """Where the paragraphs that need describing stand, each run short enough for one call."""
    for covered, group in groupby(range(len(paragraphs)), key=lambda position: paragraphs[position].covered):
        if not covered:
            for run in _short_enough(paragraphs, list(group)):
                if any(paragraphs[position].text.strip() for position in run):
                    yield run


def _short_enough(paragraphs: list[ChapterParagraph], positions: list[int]) -> Iterator[range]:
    start = positions[0]
    characters = 0
    for position in positions:
        length = len(paragraphs[position].text)
        if position > start and characters + length > _LONGEST_RUN:
            yield range(start, position)
            start, characters = position, 0
        characters += length
    yield range(start, positions[-1] + 1)


def _context(paragraphs: list[ChapterParagraph]) -> list[str]:
    return [paragraph.text[:_LONGEST_CONTEXT_PARAGRAPH] for paragraph in paragraphs if paragraph.text.strip()]
