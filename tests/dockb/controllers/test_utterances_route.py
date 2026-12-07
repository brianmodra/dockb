"""Tests for GET /api/utterances/{utterance_id}."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.controllers.auth import get_owner
from dockb.controllers.utterances import get_utterance, router, set_utterance_repo
from dockb.models.utterance import SpeakerEdge, UtteranceRecord


def _make_app() -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    app.add_api_route("/api/utterances/{utterance_id}", get_utterance, methods=["GET"])
    return app


class _StubRepo:  # pylint: disable=too-few-public-methods
    def __init__(self, record: UtteranceRecord | None) -> None:
        self.record = record
        self.calls: list[tuple[str, str]] = []

    def load_utterance(self, utterance_id: str, *, owner: str) -> UtteranceRecord | None:
        self.calls.append((utterance_id, owner))
        return self.record


class TestUtterancesRoute:
    def setup_method(self) -> None:
        self.client = TestClient(_make_app())

    def teardown_method(self) -> None:
        set_utterance_repo(None)

    def test_returns_the_owners_utterance_record(self) -> None:
        mary = SpeakerEdge(character_id="k1", title="Mary", method="name", confidence=1.0, reference="Mary")
        repo = _StubRepo(UtteranceRecord(id="p1:abc:1", paragraph_id="p1", ordinal=1, text="Hi.", text_hash="abcd", edges=(mary,)))
        set_utterance_repo(repo)

        resp = self.client.get("/api/utterances/p1:abc:1")

        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == "p1:abc:1"
        assert body["paragraph_id"] == "p1"
        assert body["text_hash"] == "abcd"
        assert body["speaker"] == {"character_id": "k1", "title": "Mary", "method": "name", "confidence": 1.0, "reference": "Mary"}
        assert repo.calls == [("p1:abc:1", "acct-1")]

    def test_an_utterance_the_owner_cannot_see_answers_404(self) -> None:
        set_utterance_repo(_StubRepo(None))

        resp = self.client.get("/api/utterances/p1:abc:1")

        assert resp.status_code == 404
        assert resp.json()["detail"] == "utterance_not_found: p1:abc:1"

    def test_without_a_repo_answers_503(self) -> None:
        assert self.client.get("/api/utterances/p1:abc:1").status_code == 503


def test_a_paragraphs_utterances_are_listed_in_order_for_their_owner() -> None:
    class _ListRepo:  # pylint: disable=too-few-public-methods
        def list_paragraph_utterances(self, paragraph_id: str, *, owner: str) -> list[UtteranceRecord]:
            assert (paragraph_id, owner) == ("p1", "acct-1")
            return [
                UtteranceRecord(id=f"p1:{ordinal}", paragraph_id="p1", ordinal=ordinal, text="Hi.", text_hash="abcd", edges=())
                for ordinal in (1, 2)
            ]

    app = FastAPI()
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    app.include_router(router)
    set_utterance_repo(_ListRepo())
    try:
        resp = TestClient(app).get("/api/utterances", params={"paragraph_id": "p1"})
    finally:
        set_utterance_repo(None)

    assert resp.status_code == 200
    assert [utterance["ordinal"] for utterance in resp.json()["utterances"]] == [1, 2]
    assert resp.json()["utterances"][0]["speaker"] is None


def test_listing_a_paragraphs_utterances_without_a_repo_answers_503() -> None:
    app = FastAPI()
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    app.include_router(router)

    assert TestClient(app).get("/api/utterances", params={"paragraph_id": "p1"}).status_code == 503
