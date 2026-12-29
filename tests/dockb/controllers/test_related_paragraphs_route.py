"""Tests for GET /api/documents/{document_id}/related-paragraphs."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.controllers.auth import get_current_user, get_owner
from dockb.controllers.related_paragraphs import router, set_passage_search
from dockb.services.passage_search import BookNotIndexedError, RelatedParagraph, RelatedParagraphs

_URL = "/api/documents/d1/related-paragraphs"


class _Search:  # pylint: disable=too-few-public-methods
    """The index of account 1's document."""

    def find_related_paragraphs(self, document_id: str, chapter_id: str, paragraph_id: str, *, owner: str) -> RelatedParagraphs:
        if (document_id, chapter_id, paragraph_id, owner) != ("d1", "c1", "p1", "acct-1"):
            raise BookNotIndexedError
        return RelatedParagraphs(["p1", "p2"], [RelatedParagraph("c7", "Opening 7", "p90", "Oke sat down.")])


@pytest.fixture(name="app")
def _app() -> Iterator[FastAPI]:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    app.dependency_overrides[get_current_user] = lambda: "abby"
    set_passage_search(_Search())
    yield app
    set_passage_search(None)


def test_the_related_paragraphs_are_answered_with_the_passage_they_belong_to(app: FastAPI) -> None:
    response = TestClient(app).get(_URL, params={"chapter_id": "c1", "paragraph_id": "p1"})

    assert response.json() == {
        "indexed": True,
        "passage_paragraph_ids": ["p1", "p2"],
        "related": [{"chapter_id": "c7", "chapter_title": "Opening 7", "paragraph_id": "p90", "quote": "Oke sat down."}],
    }


def test_another_accounts_book_looks_like_one_without_an_index(app: FastAPI) -> None:
    app.dependency_overrides[get_owner] = lambda: "acct-2"

    response = TestClient(app).get(_URL, params={"chapter_id": "c1", "paragraph_id": "p1"})

    assert response.json() == {"indexed": False, "passage_paragraph_ids": [], "related": []}


def test_both_ids_are_required(app: FastAPI) -> None:
    assert TestClient(app).get(_URL, params={"chapter_id": "c1"}).status_code == 422


def test_without_a_search_it_answers_503(app: FastAPI) -> None:
    set_passage_search(None)
    assert TestClient(app).get(_URL, params={"chapter_id": "c1", "paragraph_id": "p1"}).status_code == 503
