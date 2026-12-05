"""Tests for the chat-completion call shared by the model-backed mention passes."""

import logging
from typing import Any

import pytest

from dockb.services import mentions


class _Response:
    def raise_for_status(self) -> None:
        """Accept the response."""

    def json(self) -> dict[str, Any]:
        return {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


def _capture_posts(monkeypatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def post(url: str, **kwargs: Any) -> _Response:
        calls.append({"url": url, **kwargs})
        return _Response()

    monkeypatch.setattr(mentions.httpx2, "post", post)
    return calls


def test_the_mentions_model_defaults_to_gpt_4_1(monkeypatch) -> None:
    monkeypatch.delenv("DOCKB_MENTIONS_MODEL", raising=False)
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test")

    assert calls[0]["json"]["model"] == "gpt-4.1"


def test_the_mentions_model_follows_its_environment_override(monkeypatch) -> None:
    monkeypatch.setenv("DOCKB_MENTIONS_MODEL", "gpt-4o-mini")
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test")

    assert calls[0]["json"]["model"] == "gpt-4o-mini"


def test_each_call_logs_its_usage_under_the_callers_purpose(monkeypatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setenv("DOCKB_MENTIONS_MODEL", "gpt-4.1-mini")
    _capture_posts(monkeypatch)

    with caplog.at_level(logging.INFO, logger="dockb.services.openai_usage"):
        mentions.openai_complete("prompt", purpose="attribution chapter c9")

    assert [r.getMessage() for r in caplog.records if r.name == "dockb.services.openai_usage"] == [
        "OpenAI usage purpose=attribution chapter c9 model=gpt-4.1-mini prompt_tokens=12 cached_tokens=0 completion_tokens=3"
    ]


def test_a_call_without_instructions_or_cache_key_sends_one_user_message(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test")

    assert calls[0]["json"]["messages"] == [{"role": "user", "content": "prompt"}]
    assert "prompt_cache_key" not in calls[0]["json"]


def test_instructions_go_in_a_system_message_before_the_prompt(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test", instructions="the task")

    assert calls[0]["json"]["messages"] == [
        {"role": "system", "content": "the task"},
        {"role": "user", "content": "prompt"},
    ]


def test_a_cache_key_is_sent_as_the_prompt_cache_key(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test", cache_key="dockb-attribution-d1")

    assert calls[0]["json"]["prompt_cache_key"] == "dockb-attribution-d1"
    assert "prompt_cache_retention" not in calls[0]["json"]
