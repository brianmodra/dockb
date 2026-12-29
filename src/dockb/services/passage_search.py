"""Finds the passages of a book by what they are about, as `README_passage_search.md` specifies."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.repositories.passage_repository import FoundPassage
from dockb.services.embeddings import embed_texts
from dockb.services.openai_usage import UsageContext


class BookNotIndexedError(Exception):
    """The document has no index for search by meaning."""


class PassageIndexReader(Protocol):
    """Where the index is read; PassageRepository documents the methods."""

    def is_indexed(self, document_id: str, owner: str) -> bool:
        """Whether a search could find anything."""

    def nearest_passages(self, document_id: str, embedding: list[float], owner: str) -> list[FoundPassage]:
        """The nearest passages, best first."""


class PassageSearch:  # pylint: disable=too-few-public-methods
    """Compares a description with every passage of one document."""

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
