"""Tests for the voice routes under /api/documents/{document_id}."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.app_factory import create_app
from dockb.controllers.auth import get_current_user, get_owner
from dockb.controllers.voices import router, set_voice_analysis
from dockb.services.ai_chat import MissingApiKeyError
from dockb.services.voice_analysis import AnalysisProgress, CharacterVoice, VoiceAnalysisRunningError, VoiceNotFoundError
from dockb.services.voice_profiles import WaveringLine
from dockb.services.voice_scoring import SpokenLine

_ANALYSIS_URL = "/api/documents/d1/voice-analysis"
_VOICES_URL = "/api/documents/d1/voices"


class _Analysis:
    """Account 1's document, in which Mara was analysed."""

    def __init__(self) -> None:
        self.started: list[str | None] = []
        self.failure: Exception | None = None

    def start(self, document_id: str, character_id: str | None, *, owner: str) -> None:
        """Note what was started."""
        self._check(document_id, owner)
        if self.failure is not None:
            raise self.failure
        self.started.append(character_id)

    def progress(self, document_id: str, *, owner: str) -> AnalysisProgress:
        """Half way."""
        return AnalysisProgress("running", 2, 4) if (document_id, owner) == ("d1", "acct-1") else AnalysisProgress("none")

    def voices(self, document_id: str, character_id: str | None, *, owner: str) -> list[CharacterVoice]:
        """Mara's voice."""
        self._check(document_id, owner)
        line = SpokenLine("u1", "Ta, mate.", "c1", "p1", "mara", "Mara")
        voice = CharacterVoice("mara", "Mara", "Plain.", datetime(2026, 12, 31, tzinfo=timezone.utc), 3, [WaveringLine(line, "Odd.")])
        return [voice] if character_id in (None, "mara") else []

    @staticmethod
    def _check(document_id: str, owner: str) -> None:
        if (document_id, owner) != ("d1", "acct-1"):
            raise VoiceNotFoundError


@pytest.fixture(name="analysis")
def _analysis() -> Iterator[_Analysis]:
    analysis = _Analysis()
    set_voice_analysis(analysis)
    yield analysis
    set_voice_analysis(None)


@pytest.fixture(name="app")
def _app(analysis: _Analysis) -> FastAPI:  # pylint: disable=unused-argument
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    app.dependency_overrides[get_current_user] = lambda: "abby"
    return app


@pytest.mark.parametrize("character_id", [None, "mara"])
def test_an_analysis_is_started_for_one_character_or_for_all(app: FastAPI, analysis: _Analysis, character_id: str | None) -> None:
    assert TestClient(app).post(_ANALYSIS_URL, json={"character_id": character_id}).status_code == 202
    assert analysis.started == [character_id]


@pytest.mark.parametrize(
    ("failure", "status", "detail"),
    [
        (VoiceNotFoundError(), 404, "voice_not_found"),
        (VoiceAnalysisRunningError(), 409, "voice_analysis_running"),
        (MissingApiKeyError(), 503, "ai_key_missing"),
    ],
)
def test_an_analysis_that_cannot_start_says_why(app: FastAPI, analysis: _Analysis, failure: Exception, status: int, detail: str) -> None:
    analysis.failure = failure

    response = TestClient(app).post(_ANALYSIS_URL, json={"character_id": None})

    assert response.status_code == status
    assert response.json()["detail"].startswith(detail)


def test_the_progress_is_answered(app: FastAPI) -> None:
    assert TestClient(app).get(_ANALYSIS_URL).json() == {"state": "running", "done": 2, "total": 4}


def test_the_voices_are_answered_with_their_wavering_lines(app: FastAPI) -> None:
    assert TestClient(app).get(_VOICES_URL).json() == {
        "voices": [
            {
                "character_id": "mara",
                "title": "Mara",
                "description": "Plain.",
                "analysed_at": "2026-12-31T00:00:00+00:00",
                "unscored_lines": 3,
                "wavering": [{"utterance_id": "u1", "chapter_id": "c1", "paragraph_id": "p1", "text": "Ta, mate.", "note": "Odd."}],
            }
        ]
    }


def test_a_character_who_was_never_analysed_has_no_entry(app: FastAPI) -> None:
    assert TestClient(app).get(_VOICES_URL, params={"character_id": "oke"}).json() == {"voices": []}


def test_another_account_reaches_neither_the_analysis_nor_the_voices(app: FastAPI, analysis: _Analysis) -> None:
    app.dependency_overrides[get_owner] = lambda: "acct-2"
    client = TestClient(app)

    assert client.post(_ANALYSIS_URL, json={"character_id": None}).status_code == 404
    assert client.get(_VOICES_URL).status_code == 404
    assert client.get(_ANALYSIS_URL).json()["state"] == "none"
    assert not analysis.started


def test_the_application_asks_for_a_session(analysis: _Analysis) -> None:
    client = TestClient(create_app())

    answers = [client.post(_ANALYSIS_URL, json={}), client.get(_ANALYSIS_URL), client.get(_VOICES_URL)]

    assert [answer.status_code for answer in answers] == [401] * 3
    assert not analysis.started


def test_without_an_analysis_every_route_answers_503(app: FastAPI) -> None:
    set_voice_analysis(None)
    client = TestClient(app)

    answers = [client.post(_ANALYSIS_URL, json={}), client.get(_ANALYSIS_URL), client.get(_VOICES_URL)]

    assert [answer.status_code for answer in answers] == [503] * 3
