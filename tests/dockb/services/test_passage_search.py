"""Tests for the search by meaning: what is paid for, and what it compares."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.repositories.passage_repository import FoundPassage
from dockb.services.openai_usage import UsageContext
from dockb.services.passage_search import BookNotIndexedError, PassageSearch

_FOUND = [FoundPassage("c1", "Opening 1", 0, [])]


class _Index:
    """The index of one account's document."""

    def __init__(self, indexed: bool = True) -> None:
        self.indexed = indexed
        self.compared: list[tuple[str, list[float], str]] = []

    def is_indexed(self, document_id: str, owner: str) -> bool:
        return self.indexed and (document_id, owner) == ("d1", "acct-1")

    def nearest_passages(self, document_id: str, embedding: list[float], owner: str) -> list[FoundPassage]:
        self.compared.append((document_id, embedding, owner))
        return _FOUND


def _search(index: _Index) -> tuple[PassageSearch, list[tuple[list[str], UsageContext]]]:
    embedded: list[tuple[list[str], UsageContext]] = []

    def embed(texts: Sequence[str], usage_context: UsageContext) -> list[list[float]]:
        embedded.append((list(texts), usage_context))
        return [[0.5]]

    return PassageSearch(index, embed=embed), embedded


def test_the_description_is_embedded_as_it_is_written_and_compared() -> None:
    index = _Index()
    search, embedded = _search(index)

    assert search.find("d1", "she leaves him", owner="acct-1") == _FOUND

    assert embedded == [(["she leaves him"], UsageContext("acct-1", UsagePurpose.PASSAGE_EMBEDDING, "d1"))]
    assert index.compared == [("d1", [0.5], "acct-1")]


@pytest.mark.parametrize(("indexed", "owner"), [(False, "acct-1"), (True, "acct-2")])
def test_a_book_without_an_index_costs_nothing(indexed: bool, owner: str) -> None:
    index = _Index(indexed)
    search, embedded = _search(index)

    with pytest.raises(BookNotIndexedError):
        search.find("d1", "she leaves him", owner=owner)

    assert not embedded and not index.compared
