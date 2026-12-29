"""Finds the passages of a book by what they are about, as `README_passage_search.md` specifies."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.repositories.passage_repository import FoundPassage, NearestParagraph, PassagePlace
from dockb.services.embeddings import embed_texts
from dockb.services.openai_usage import UsageContext

_LONGEST_QUOTE_WORDS = 10


@dataclass(frozen=True)
class RelatedParagraph:
    """A paragraph of another chapter, and the start of its text."""

    chapter_id: str
    chapter_title: str
    paragraph_id: str
    quote: str


@dataclass(frozen=True)
class RelatedParagraphs:
    """The paragraphs related to one passage, and the passage's own, which all have the same related ones."""

    passage_paragraph_ids: list[str]
    related: list[RelatedParagraph]


class BookNotIndexedError(Exception):
    """The document has no index for search by meaning."""


class ParagraphNotIndexedError(Exception):
    """The paragraph is not in the chapter, or its chapter has no passages yet."""


class PassageIndexReader(Protocol):
    """Where the index is read; PassageRepository documents the methods."""

    def is_indexed(self, document_id: str, owner: str) -> bool:
        """Whether a search could find anything."""

    def nearest_passages(self, document_id: str, embedding: list[float], owner: str) -> list[FoundPassage]:
        """The nearest passages, best first."""

    def passage_at(self, document_id: str, chapter_id: str, paragraph_id: str, owner: str) -> PassagePlace | None:
        """The passage that stands for the paragraph."""

    def related_passages(self, document_id: str, passage_id: str, owner: str) -> list[FoundPassage]:
        """The nearest passages in other chapters, nearest first."""

    def related_paragraphs(self, document_id: str, passage_id: str, owner: str) -> list[NearestParagraph]:
        """One paragraph for each of those passages."""


class PassageSearch:
    """Finds passages of one document by a description, or by their nearness to another passage."""

    def __init__(
        self, index: PassageIndexReader, *, embed: Callable[[Sequence[str], UsageContext], list[list[float]]] = embed_texts
    ) -> None:
        self._index = index
        self._embed = embed

    def find(self, document_id: str, description: str, *, owner: str) -> list[FoundPassage]:
        """The passages of *owner*'s document nearest in meaning to *description*, best first.

        Embedding the description is paid for, so a book without an index raises ``BookNotIndexedError`` before it.
        """
        if not self._index.is_indexed(document_id, owner):
            raise BookNotIndexedError
        usage_context = UsageContext(account_id=owner, purpose=UsagePurpose.PASSAGE_EMBEDDING, document_id=document_id)
        return self._index.nearest_passages(document_id, self._embed([description], usage_context)[0], owner)

    def find_related(self, document_id: str, chapter_id: str, paragraph_id: str, *, owner: str) -> list[FoundPassage]:
        """The passages in other chapters nearest in meaning to the one at the paragraph, nearest first."""
        place = self._place(document_id, chapter_id, paragraph_id, owner)
        if place is None:
            raise ParagraphNotIndexedError
        return self._index.related_passages(document_id, place.id, owner)

    def find_related_paragraphs(self, document_id: str, chapter_id: str, paragraph_id: str, *, owner: str) -> RelatedParagraphs:
        """What the editor lists beside the paragraph, which is nothing when no passage stands for it."""
        place = self._place(document_id, chapter_id, paragraph_id, owner)
        if place is None:
            return RelatedParagraphs([], [])
        nearest = self._index.related_paragraphs(document_id, place.id, owner)
        return RelatedParagraphs(
            place.paragraph_ids,
            [RelatedParagraph(found.chapter_id, found.chapter_title, found.paragraph_id, _quote(found.sentences)) for found in nearest],
        )

    def _place(self, document_id: str, chapter_id: str, paragraph_id: str, owner: str) -> PassagePlace | None:
        if not self._index.is_indexed(document_id, owner):
            raise BookNotIndexedError
        return self._index.passage_at(document_id, chapter_id, paragraph_id, owner)


def _quote(sentences: list[str]) -> str:
    """The first sentence that has words, cut to ``_LONGEST_QUOTE_WORDS``."""
    words = next(filter(None, map(str.split, sentences)), [])
    return " ".join(words[:_LONGEST_QUOTE_WORDS]) + ("…" if len(words) > _LONGEST_QUOTE_WORDS else "")
