"""Tests for POST /api/word-notes."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from dockb.app_factory import create_app
from dockb.controllers.auth import get_current_user
from dockb.controllers.word_notes import MAX_CHAPTER_CHARS, set_word_notes_service
from dockb.services.word_notes import WordNote


class _StubService:  # pylint: disable=too-few-public-methods
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], str]] = []

    def notes(self, paragraphs: list[str], language: str) -> list[list[WordNote]]:
        self.calls.append((paragraphs, language))
        return [[WordNote("gerund", 0, 7, "A gerund.")], []]


@pytest.fixture(name="service")
def _service() -> Iterator[_StubService]:
    service = _StubService()
    set_word_notes_service(service)
    yield service
    set_word_notes_service(None)


@pytest.fixture(name="client")
def _client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: "abby"
    return TestClient(app)


def test_answers_each_paragraphs_notes_in_order(client: TestClient, service: _StubService) -> None:
    response = client.post("/api/word-notes", json={"paragraphs": ["Running was fun.", "He left."], "language": "en-GB"})

    assert response.status_code == 200
    assert response.json() == {"paragraphs": [[{"kind": "gerund", "start": 0, "end": 7, "message": "A gerund."}], []]}
    assert service.calls == [(["Running was fun.", "He left."], "en-GB")]


def test_counts_an_emoji_as_the_editor_does(client: TestClient, service: _StubService) -> None:
    body = {"paragraphs": ["Run \U0001f600 on.", "He left."], "language": "en-GB"}

    notes = client.post("/api/word-notes", json=body).json()["paragraphs"][0]

    assert service.calls[0][0] == body["paragraphs"]
    assert [(note["start"], note["end"]) for note in notes] == [(0, 8)]


def test_refuses_more_text_than_a_chapter_holds(client: TestClient, service: _StubService) -> None:
    response = client.post("/api/word-notes", json={"paragraphs": ["a" * MAX_CHAPTER_CHARS, "b"], "language": "en-US"})

    assert response.status_code == 422
    assert not service.calls


def test_answers_503_without_a_language_model(client: TestClient) -> None:
    set_word_notes_service(None)

    assert client.post("/api/word-notes", json={"paragraphs": ["Hi."], "language": "en-US"}).status_code == 503


def test_needs_a_session(service: _StubService) -> None:
    response = TestClient(create_app()).post("/api/word-notes", json={"paragraphs": ["Hi."], "language": "en-US"})

    assert response.status_code in {401, 503}
    assert not service.calls
