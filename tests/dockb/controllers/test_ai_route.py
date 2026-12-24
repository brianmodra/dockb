"""Tests for POST /api/ai/chat."""

from __future__ import annotations

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.controllers.ai import MAX_PROMPT_CHARS, chat, set_ai_service
from dockb.controllers.auth import get_owner
from dockb.services.ai_chat import ChatLimitReachedError, MissingApiKeyError


def _make_app(overridden_owner: str | None = None) -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[get_owner] = lambda: overridden_owner or "account-0"
    app.add_api_route("/api/ai/chat", chat, methods=["POST"])
    return app


class _StubService:  # pylint: disable=too-few-public-methods
    def __init__(self, reply: str = "the reply", error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls: list[tuple[str, str, str | None]] = []

    def complete(self, prompt: str, account_id: str = "", document_id: str | None = None) -> str:
        self.calls.append((prompt, account_id, document_id))
        if self.error is not None:
            raise self.error
        return self.reply


class TestChatRoute:
    """POST /api/ai/chat sends the prompt and the account id, returns the reply."""

    def setup_method(self) -> None:
        self.service: _StubService | None = None
        self.client = TestClient(_make_app())

    def teardown_method(self) -> None:
        set_ai_service(None)
        self.client.app.dependency_overrides.pop(get_owner, None)

    def _wire(self, service: _StubService, owner: str | None = None) -> None:
        self.service = service
        set_ai_service(service)
        if owner is not None:
            self.client = TestClient(_make_app(owner))
            set_ai_service(service)

    def test_returns_the_model_reply(self) -> None:
        self._wire(_StubService("answer"))
        resp = self.client.post("/api/ai/chat", json={"prompt": "hello"})
        assert resp.status_code == 200
        assert resp.json() == {"reply": "answer"}
        assert self.service is not None and self.service.calls == [("hello", "account-0", None)]

    def test_without_a_service_answers_503(self) -> None:
        resp = self.client.post("/api/ai/chat", json={"prompt": "hello"})
        assert resp.status_code == 503

    def test_missing_api_key_answers_503(self) -> None:
        self._wire(_StubService(error=MissingApiKeyError("internal detail")))
        resp = self.client.post("/api/ai/chat", json={"prompt": "hello"})
        assert resp.status_code == 503
        assert resp.json()["detail"].startswith("ai_key_missing: ")
        assert "internal detail" not in resp.text

    def test_an_openai_failure_answers_502_and_only_the_log_says_why(self, caplog: pytest.LogCaptureFixture) -> None:
        self._wire(_StubService(error=RuntimeError("internal detail")))
        with caplog.at_level(logging.ERROR):
            resp = self.client.post("/api/ai/chat", json={"prompt": "hello"})
        assert resp.status_code == 502
        assert resp.json()["detail"].startswith("ai_unavailable: ")
        assert "internal detail" not in resp.text
        assert "internal detail" in caplog.text

    @pytest.mark.parametrize(
        ("retry_after", "header", "wait"),
        [
            (0.2, "1", "1 minute"),
            (60, "60", "1 minute"),
            (61, "61", "2 minutes"),
            (3600, "3600", "1 hour"),
            (11_100.5, "11101", "3 hours 6 minutes"),
        ],
    )
    def test_an_account_over_its_limit_is_told_how_long_to_wait(self, retry_after: float, header: str, wait: str) -> None:
        self._wire(_StubService(error=ChatLimitReachedError(retry_after)))
        resp = self.client.post("/api/ai/chat", json={"prompt": "hello"})
        assert resp.status_code == 429
        assert resp.headers["Retry-After"] == header
        assert resp.json()["detail"] == f"ai_chat_limit: no chat requests are left for now; try again in {wait}"

    def test_a_prompt_over_the_limit_is_refused_and_not_sent(self) -> None:
        service = _StubService()
        self._wire(service)
        resp = self.client.post("/api/ai/chat", json={"prompt": "a" * (MAX_PROMPT_CHARS + 1)})
        assert resp.status_code == 422
        assert resp.json()["detail"] == "the prompt is longer than 50000 characters"
        assert not service.calls
        assert self.client.post("/api/ai/chat", json={"prompt": "a" * MAX_PROMPT_CHARS}).status_code == 200

    def test_an_empty_prompt_is_rejected(self) -> None:
        self._wire(_StubService())
        resp = self.client.post("/api/ai/chat", json={"prompt": ""})
        assert resp.status_code == 422
        assert resp.json()["detail"][0]["loc"][-1] == "prompt"

    def test_the_prompt_is_sent_for_the_signed_in_account(self) -> None:
        self._wire(_StubService("answer"), owner="account-9")
        resp = self.client.post("/api/ai/chat", json={"prompt": "hello"})
        assert resp.status_code == 200
        assert self.service is not None and self.service.calls == [("hello", "account-9", None)]

    def test_the_open_document_rides_with_the_prompt(self) -> None:
        self._wire(_StubService("answer"))
        resp = self.client.post("/api/ai/chat", json={"prompt": "hello", "document_id": "d1"})
        assert resp.status_code == 200
        assert self.service is not None and self.service.calls == [("hello", "account-0", "d1")]
