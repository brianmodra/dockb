"""Tests for POST /api/ai/analyse-pov."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from dockb.app_factory import create_app
from dockb.controllers.ai import MAX_POV_CHARS, set_pov_service
from dockb.controllers.auth import get_current_user, get_owner
from dockb.exceptions import ChapterNotFoundError
from dockb.services.ai_chat import MissingApiKeyError
from dockb.services.pov_analysis import NoNarrativePerspectiveError, PovProblem

_URL = "/api/ai/analyse-pov"
_BODY = {"chapter_id": "ch-1", "paragraphs": ["He ran.", "She hid."], "preceding": "Ed woke."}


class _StubService:  # pylint: disable=too-few-public-methods
    def __init__(self) -> None:
        self.error: Exception | None = None
        self.calls: list[tuple[str, list[str], str, str]] = []

    def analyse(self, chapter_id: str, paragraphs: list[str], preceding: str, *, owner: str) -> list[list[PovProblem]]:
        self.calls.append((chapter_id, paragraphs, preceding, owner))
        if self.error is not None:
            raise self.error
        return [[PovProblem(0, 7, "Head hop", "He cannot know.")], []]


@pytest.fixture(name="service")
def _service() -> Iterator[_StubService]:
    service = _StubService()
    set_pov_service(service)
    yield service
    set_pov_service(None)


@pytest.fixture(name="client")
def _client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: "abby"
    app.dependency_overrides[get_owner] = lambda: "abby"
    return TestClient(app)


def test_answers_each_paragraphs_problems_in_order(client: TestClient, service: _StubService) -> None:
    response = client.post(_URL, json=_BODY)

    assert response.status_code == 200
    assert response.json() == {"paragraphs": [[{"start": 0, "end": 7, "problem": "Head hop", "explanation": "He cannot know."}], []]}
    assert service.calls == [("ch-1", ["He ran.", "She hid."], "Ed woke.", "abby")]


def test_the_preceding_paragraph_is_optional(client: TestClient, service: _StubService) -> None:
    assert client.post(_URL, json={"chapter_id": "ch-1", "paragraphs": ["He ran."]}).status_code == 200
    assert service.calls[0][2] == ""


@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (ChapterNotFoundError("ch-1"), 404, "chapter_not_found"),
        (NoNarrativePerspectiveError("none"), 409, "no_narrative_perspective"),
        (MissingApiKeyError("no key"), 503, "ai_key_missing"),
        (RuntimeError("boom"), 502, "ai_unavailable"),
    ],
)
def test_each_failure_has_its_own_status(client: TestClient, service: _StubService, error: Exception, status: int, detail: str) -> None:
    service.error = error

    response = client.post(_URL, json=_BODY)

    assert response.status_code == status
    assert response.json()["detail"].startswith(detail)


@pytest.mark.parametrize(
    "body",
    [
        {"paragraphs": ["a" * MAX_POV_CHARS, "b"]},
        {"paragraphs": ["a" * MAX_POV_CHARS], "preceding": "b"},
        {"paragraphs": []},
    ],
)
def test_refuses_too_much_text_or_none(client: TestClient, service: _StubService, body: dict[str, object]) -> None:
    assert client.post(_URL, json={"chapter_id": "ch-1", **body}).status_code == 422
    assert not service.calls


def test_answers_503_without_a_language_model(client: TestClient) -> None:
    set_pov_service(None)

    assert client.post(_URL, json=_BODY).status_code == 503


def test_needs_a_session(service: _StubService) -> None:
    assert TestClient(create_app()).post(_URL, json=_BODY).status_code in {401, 503}
    assert not service.calls
