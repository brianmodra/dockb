"""Tests for GET /api/documents/{document_id}/characters/match."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.controllers.auth import get_owner
from dockb.controllers.chapters import get_ch_service
from dockb.controllers.documents import match_character


class _StubChapterService:  # pylint: disable=too-few-public-methods
    def __init__(self, match: dict[str, str] | None) -> None:
        self.match = match
        self.calls: list[tuple[str, str, str]] = []

    def match_character(self, document_id: str, name: str, *, owner: str) -> dict[str, str] | None:
        self.calls.append((document_id, name, owner))
        return self.match


def _client(service: Any) -> TestClient:
    app = FastAPI()
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    app.dependency_overrides[get_ch_service] = lambda: service
    app.add_api_route("/api/documents/{document_id}/characters/match", match_character, methods=["GET"])
    return TestClient(app)


def test_answers_the_matched_character():
    service = _StubChapterService({"id": "k1", "title": "Karakas"})

    resp = _client(service).get("/api/documents/d1/characters/match", params={"name": "Kiral"})

    assert resp.status_code == 200
    assert resp.json() == {"character": {"id": "k1", "title": "Karakas"}}
    assert service.calls == [("d1", "Kiral", "acct-1")]


def test_answers_null_when_nothing_matches():
    resp = _client(_StubChapterService(None)).get("/api/documents/d1/characters/match", params={"name": "Nobody"})

    assert resp.status_code == 200
    assert resp.json() == {"character": None}
