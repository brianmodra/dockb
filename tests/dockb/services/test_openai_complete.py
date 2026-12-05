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


def test_the_call_sends_the_model_its_caller_names(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test", model="gpt-4.1-nano")

    assert calls[0]["json"]["model"] == "gpt-4.1-nano"


@pytest.mark.parametrize(
    ("setting", "default"),
    [
        ("DOCKB_MENTION_JUDGE_MODEL", "gpt-4.1-mini"),
        ("DOCKB_ATTRIBUTION_MODEL", "gpt-4.1"),
    ],
)
def test_each_pass_has_its_own_model_setting_and_default(monkeypatch, setting: str, default: str) -> None:
    read_model = {"DOCKB_MENTION_JUDGE_MODEL": mentions.mention_judge_model, "DOCKB_ATTRIBUTION_MODEL": mentions.attribution_model}[setting]
    monkeypatch.delenv("DOCKB_MENTION_JUDGE_MODEL", raising=False)
    monkeypatch.delenv("DOCKB_ATTRIBUTION_MODEL", raising=False)

    assert read_model() == default
    monkeypatch.setenv(setting, "")
    assert read_model() == default
    monkeypatch.setenv(setting, "  ")
    assert read_model() == default
    monkeypatch.setenv(setting, "gpt-test")
    assert read_model() == "gpt-test"


def test_one_pass_model_setting_leaves_the_other_alone(monkeypatch) -> None:
    monkeypatch.delenv("DOCKB_ATTRIBUTION_MODEL", raising=False)
    monkeypatch.setenv("DOCKB_MENTION_JUDGE_MODEL", "gpt-test")

    assert mentions.attribution_model() == "gpt-4.1"


def test_the_retired_mentions_model_setting_is_ignored(monkeypatch) -> None:
    monkeypatch.delenv("DOCKB_MENTION_JUDGE_MODEL", raising=False)
    monkeypatch.delenv("DOCKB_ATTRIBUTION_MODEL", raising=False)
    monkeypatch.setenv("DOCKB_MENTIONS_MODEL", "gpt-retired")

    assert mentions.mention_judge_model() == "gpt-4.1-mini"
    assert mentions.attribution_model() == "gpt-4.1"


def test_each_call_logs_its_usage_under_the_callers_purpose(monkeypatch, caplog: pytest.LogCaptureFixture) -> None:
    _capture_posts(monkeypatch)

    with caplog.at_level(logging.INFO, logger="dockb.services.openai_usage"):
        mentions.openai_complete("prompt", purpose="attribution chapter c9", model="gpt-4.1-mini")

    assert [r.getMessage() for r in caplog.records if r.name == "dockb.services.openai_usage"] == [
        "OpenAI usage purpose=attribution chapter c9 model=gpt-4.1-mini prompt_tokens=12 cached_tokens=0 completion_tokens=3"
    ]


def test_a_call_without_instructions_or_cache_key_sends_one_user_message(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test", model="gpt-4.1")

    assert calls[0]["json"]["messages"] == [{"role": "user", "content": "prompt"}]
    assert "prompt_cache_key" not in calls[0]["json"]


def test_instructions_go_in_a_system_message_before_the_prompt(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test", model="gpt-4.1", instructions="the task")

    assert calls[0]["json"]["messages"] == [
        {"role": "system", "content": "the task"},
        {"role": "user", "content": "prompt"},
    ]


def test_a_cache_key_is_sent_as_the_prompt_cache_key(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", purpose="test", model="gpt-4.1", cache_key="dockb-attribution-d1")

    assert calls[0]["json"]["prompt_cache_key"] == "dockb-attribution-d1"
    assert "prompt_cache_retention" not in calls[0]["json"]
