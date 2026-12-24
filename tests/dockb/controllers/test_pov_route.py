"""Tests for POST /api/ai/analyse-pov."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from dockb.app_factory import create_app
from dockb.controllers.ai import MAX_POV_CHARS, set_pov_service
from dockb.controllers.auth import get_current_user, get_owner
from dockb.controllers.word_notes import MAX_CHAPTER_CHARS
from dockb.exceptions import ChapterNotFoundError
from dockb.services.ai_chat import MissingApiKeyError
from dockb.services.pov_analysis import NoNarrativePerspectiveError, PovProblem, RememberedPov

_URL = "/api/ai/analyse-pov"
_BODY = {"chapter_id": "ch-1", "paragraphs": ["He ran.", "She hid."], "preceding": "Ed woke."}


_HEAD_HOP = {
    "start": 0,
    "end": 7,
    "problem": "Head hop",
    "explanation": "He cannot know.",
    "ignored": False,
    "suggestion": "say what he sees",
    "examples": ["He left."],
}


class _StubService:  # pylint: disable=too-few-public-methods
    def __init__(self) -> None:
        self.error: Exception | None = None
        self.ignored: list[tuple[str, str, bool, str]] = []
        self.calls: list[tuple[str, list[str], str, str]] = []
        self.scene_starts: list[list[int]] = []

    def analyse(
        self, chapter_id: str, paragraphs: list[str], preceding: str, *, owner: str, scene_starts: list[int]
    ) -> list[list[PovProblem]]:
        self.calls.append((chapter_id, paragraphs, preceding, owner))
        self.scene_starts.append(scene_starts)
        if self.error is not None:
            raise self.error
        return [[PovProblem(0, 7, "Head hop", "He cannot know.", suggestion="say what he sees", examples=("He left.",))], []]

    def remembered(self, chapter_id: str, paragraphs: list[str], *, owner: str) -> list[RememberedPov]:
        self.calls.append((chapter_id, paragraphs, "", owner))
        if self.error is not None:
            raise self.error
        return [
            RememberedPov(False, [PovProblem(0, 7, "Head hop", "He cannot know.", suggestion="say what he sees", examples=("He left.",))]),
            RememberedPov(True, []),
        ]

    def set_ignored(self, chapter_id: str, sentence: str, ignored: bool, *, owner: str) -> None:
        self.ignored.append((chapter_id, sentence, ignored, owner))
        if self.error is not None:
            raise self.error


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
    assert response.json() == {"paragraphs": [[_HEAD_HOP], []]}
    assert service.calls == [("ch-1", ["He ran.", "She hid."], "Ed woke.", "abby")]


@pytest.mark.parametrize("url", [_URL, "/api/ai/pov-results"])
@pytest.mark.usefixtures("service")
def test_counts_an_emoji_as_the_editor_does(client: TestClient, url: str) -> None:
    body = {"chapter_id": "ch-1", "paragraphs": ["\U0001f600 I ran.", "She hid."]}

    first = client.post(url, json=body).json()["paragraphs"][0]

    problems = first if url == _URL else first["problems"]
    assert [(problem["start"], problem["end"]) for problem in problems] == [(0, 8)]


def test_passes_on_the_paragraphs_that_open_a_scene(client: TestClient, service: _StubService) -> None:
    assert client.post(_URL, json={**_BODY, "scene_starts": [1]}).status_code == 200
    assert client.post(_URL, json=_BODY).status_code == 200

    assert service.scene_starts == [[1], []]


def test_the_preceding_paragraph_is_optional(client: TestClient, service: _StubService) -> None:
    assert client.post(_URL, json={"chapter_id": "ch-1", "paragraphs": ["He ran.", ""]}).status_code == 200
    assert service.calls[0][2] == ""


@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (ChapterNotFoundError("ch-1"), 404, "chapter_not_found"),
        (NoNarrativePerspectiveError("none"), 409, "no_narrative_perspective"),
        (MissingApiKeyError("internal detail"), 503, "ai_key_missing"),
        (RuntimeError("internal detail"), 502, "ai_unavailable"),
    ],
)
def test_each_failure_has_its_own_status(client: TestClient, service: _StubService, error: Exception, status: int, detail: str) -> None:
    service.error = error

    response = client.post(_URL, json=_BODY)

    assert response.status_code == status
    assert response.json()["detail"].startswith(detail)
    assert "internal detail" not in response.text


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


class TestPovResults:
    """POST /api/ai/pov-results answers what is already known, without the model."""

    _URL = "/api/ai/pov-results"
    _BODY = {"chapter_id": "ch-1", "paragraphs": ["He ran.", "She hid."]}

    def test_answers_what_is_known_of_each_paragraph(self, client: TestClient, service: _StubService) -> None:
        response = client.post(self._URL, json=self._BODY)

        assert response.status_code == 200
        assert response.json() == {
            "paragraphs": [
                {"analysed": False, "problems": [_HEAD_HOP]},
                {"analysed": True, "problems": []},
            ]
        }
        assert service.calls == [("ch-1", ["He ran.", "She hid."], "", "abby")]

    def test_an_unknown_chapter_answers_404(self, client: TestClient, service: _StubService) -> None:
        service.error = ChapterNotFoundError("ch-1")

        assert client.post(self._URL, json=self._BODY).status_code == 404

    def test_takes_a_whole_chapter_but_not_more(self, client: TestClient, service: _StubService) -> None:
        longer_than_one_analysis = {"chapter_id": "ch-1", "paragraphs": ["a" * MAX_POV_CHARS, "b"]}
        assert client.post(self._URL, json=longer_than_one_analysis).status_code == 200

        too_long = {"chapter_id": "ch-1", "paragraphs": ["a" * MAX_CHAPTER_CHARS, "b"]}
        assert client.post(self._URL, json=too_long).status_code == 422
        assert len(service.calls) == 1

    def test_needs_the_service_and_a_session(self, client: TestClient, service: _StubService) -> None:
        assert TestClient(create_app()).post(self._URL, json=self._BODY).status_code in {401, 503}
        set_pov_service(None)
        assert client.post(self._URL, json=self._BODY).status_code == 503
        assert not service.calls


class TestIgnorePovSentence:
    """PUT /api/ai/ignored-pov-sentences ignores a sentence or stops ignoring it."""

    _URL = "/api/ai/ignored-pov-sentences"
    _BODY = {"chapter_id": "ch-1", "sentence": "He ran.", "ignored": True}

    def test_passes_the_choice_on_for_the_signed_in_account(self, client: TestClient, service: _StubService) -> None:
        assert client.put(self._URL, json=self._BODY).json() == {"ignored": True}
        assert client.put(self._URL, json={**self._BODY, "ignored": False}).json() == {"ignored": False}
        assert service.ignored == [("ch-1", "He ran.", True, "abby"), ("ch-1", "He ran.", False, "abby")]

    def test_an_unknown_chapter_answers_404(self, client: TestClient, service: _StubService) -> None:
        service.error = ChapterNotFoundError("ch-1")

        assert client.put(self._URL, json=self._BODY).status_code == 404

    @pytest.mark.parametrize("sentence", ["", "a" * (MAX_POV_CHARS + 1)])
    def test_refuses_an_empty_or_oversized_sentence(self, client: TestClient, service: _StubService, sentence: str) -> None:
        assert client.put(self._URL, json={**self._BODY, "sentence": sentence}).status_code == 422
        assert not service.ignored

    def test_needs_the_service(self, client: TestClient, service: _StubService) -> None:
        set_pov_service(None)

        assert client.put(self._URL, json=self._BODY).status_code == 503
        assert not service.ignored
