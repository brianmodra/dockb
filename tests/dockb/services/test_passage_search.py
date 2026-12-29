"""Tests for the search by meaning: what is paid for, and what it compares."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.repositories.passage_repository import FoundPassage, NearestParagraph, PassagePlace
from dockb.services.openai_usage import UsageContext
from dockb.services.passage_search import BookNotIndexedError, ParagraphNotIndexedError, PassageSearch, RelatedParagraph, RelatedParagraphs

_FOUND = [FoundPassage("c1", "Opening 1", 0, [])]


class _Index:
    """The index of one account's document."""

    def __init__(self, indexed: bool = True) -> None:
        self.indexed = indexed
        self.compared: list[tuple[str, list[float], str]] = []
        self.nearest: list[NearestParagraph] = []

    def is_indexed(self, document_id: str, owner: str) -> bool:
        return self.indexed and (document_id, owner) == ("d1", "acct-1")

    def nearest_passages(self, document_id: str, embedding: list[float], owner: str) -> list[FoundPassage]:
        self.compared.append((document_id, embedding, owner))
        return _FOUND

    def passage_at(self, document_id: str, chapter_id: str, paragraph_id: str, owner: str) -> PassagePlace | None:
        known = (document_id, chapter_id, paragraph_id, owner) == ("d1", "c1", "p1", "acct-1")
        return PassagePlace("x1", ["p1", "p2"]) if known else None

    def related_paragraphs(self, document_id: str, passage_id: str, owner: str) -> list[NearestParagraph]:
        return self.nearest if (document_id, passage_id, owner) == ("d1", "x1", "acct-1") else []

    def related_passages(self, document_id: str, passage_id: str, owner: str) -> list[FoundPassage]:
        return _FOUND if (document_id, passage_id, owner) == ("d1", "x1", "acct-1") else []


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


def test_related_passages_are_those_nearest_to_the_paragraphs_passage_and_cost_nothing() -> None:
    search, embedded = _search(_Index())

    assert search.find_related("d1", "c1", "p1", owner="acct-1") == _FOUND
    assert not embedded


def test_a_paragraph_without_a_passage_is_told_apart_from_a_book_without_an_index() -> None:
    with pytest.raises(ParagraphNotIndexedError):
        _search(_Index())[0].find_related("d1", "c1", "p-unknown", owner="acct-1")
    with pytest.raises(BookNotIndexedError):
        _search(_Index(indexed=False))[0].find_related("d1", "c1", "p1", owner="acct-1")


@pytest.mark.parametrize(
    ("sentences", "quote"),
    [
        (["Oke sat down. ", "Jael left."], "Oke sat down."),
        (["one two three four five six seven eight nine ten."], "one two three four five six seven eight nine ten."),
        (["one two three four five six seven eight nine ten eleven."], "one two three four five six seven eight nine ten…"),
        (["  ", "“Where\u00a0 were  you?” "], "“Where were you?”"),
        ([], ""),
    ],
)
def test_a_related_paragraph_is_quoted_by_its_first_sentence_or_ten_words(sentences: list[str], quote: str) -> None:
    index = _Index()
    index.nearest = [NearestParagraph("c7", "Opening 7", "p90", sentences)]

    found = _search(index)[0].find_related_paragraphs("d1", "c1", "p1", owner="acct-1")

    assert found == RelatedParagraphs(["p1", "p2"], [RelatedParagraph("c7", "Opening 7", "p90", quote)])


def test_a_paragraph_without_a_passage_has_no_related_paragraphs() -> None:
    assert _search(_Index())[0].find_related_paragraphs("d1", "c1", "p-new", owner="acct-1") == RelatedParagraphs([], [])
    with pytest.raises(BookNotIndexedError):
        _search(_Index(indexed=False))[0].find_related_paragraphs("d1", "c1", "p1", owner="acct-1")
