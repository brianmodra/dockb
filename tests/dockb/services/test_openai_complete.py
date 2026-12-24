"""Tests for the chat-completion call shared by the model-backed mention passes."""

import logging
from typing import Any

import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage, UsagePurpose
from dockb.services import ai_chat, mentions
from dockb.services.openai_usage import UsageContext

_JUDGE = UsageContext(account_id="acct-1", purpose=UsagePurpose.MENTION_JUDGE)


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

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1-nano")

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
        mentions.openai_complete(
            "prompt",
            usage_context=UsageContext(account_id="acct-1", purpose=UsagePurpose.ATTRIBUTION, chapter_id="c9"),
            model="gpt-4.1-mini",
        )

    assert [r.getMessage() for r in caplog.records if r.name == "dockb.services.openai_usage"] == [
        "OpenAI usage purpose=attribution model=gpt-4.1-mini prompt_tokens=12 cached_tokens=0 completion_tokens=3 chapter=c9"
    ]


def test_a_call_without_instructions_or_cache_key_sends_one_user_message(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1")

    assert calls[0]["json"]["messages"] == [{"role": "user", "content": "prompt"}]
    assert "prompt_cache_key" not in calls[0]["json"]


def test_instructions_go_in_a_system_message_before_the_prompt(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1", instructions="the task")

    assert calls[0]["json"]["messages"] == [
        {"role": "system", "content": "the task"},
        {"role": "user", "content": "prompt"},
    ]


def test_a_cache_key_is_sent_as_the_prompt_cache_key(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1", cache_key="dockb-attribution-d1")

    assert calls[0]["json"]["prompt_cache_key"] == "dockb-attribution-d1"
    assert "prompt_cache_retention" not in calls[0]["json"]


class _Reply:
    def __init__(self, body: dict[str, Any]) -> None:
        self._body = body

    def raise_for_status(self) -> None:
        """Accept the response."""

    def json(self) -> dict[str, Any]:
        return self._body


def _answer_with(monkeypatch, message: dict[str, Any], finish_reason: str = "stop") -> None:
    body = {"choices": [{"message": message, "finish_reason": finish_reason}]}
    monkeypatch.setattr(mentions.httpx2, "post", lambda url, **kwargs: _Reply(body))


def test_every_call_asks_for_json_mode(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1")

    assert calls[0]["json"]["response_format"] == {"type": "json_object"}


def test_a_refused_answer_fails_the_call_with_the_refusal(monkeypatch) -> None:
    _answer_with(monkeypatch, {"content": None, "refusal": "I can't help with that."})

    with pytest.raises(RuntimeError, match="The model refused: I can't help with that."):
        mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1")


def test_an_answer_cut_off_at_the_token_limit_fails_the_call(monkeypatch) -> None:
    _answer_with(monkeypatch, {"content": '{"paragraphs": {"P1": {'}, finish_reason="length")

    with pytest.raises(RuntimeError, match="The model's answer was cut off at the token limit"):
        mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1")


def test_a_complete_answer_is_returned_as_its_text(monkeypatch) -> None:
    _answer_with(monkeypatch, {"content": '{"1": true}'})

    assert mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1") == '{"1": true}'


@pytest.mark.parametrize(
    "choice",
    [
        {"message": {"content": None, "refusal": "no"}},
        {"message": {"content": "{"}, "finish_reason": "length"},
    ],
)
def test_a_refused_or_cut_off_answer_is_recorded_because_it_is_billed_too(
    monkeypatch, recorded_usage: list[ModelUsage], choice: dict[str, Any]
) -> None:
    body = {"choices": [choice], "usage": {"prompt_tokens": 12, "completion_tokens": 3}}
    monkeypatch.setattr(mentions.httpx2, "post", lambda _url, **_kwargs: _Reply(body))

    with pytest.raises(RuntimeError):
        mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1")

    assert [(row.account_id, row.purpose, row.model) for row in recorded_usage] == [("acct-1", UsagePurpose.MENTION_JUDGE, "gpt-4.1")]


def test_a_call_that_does_not_say_whose_it_is_is_refused(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    with pytest.raises(TypeError):
        mentions.openai_complete("prompt", model="gpt-4.1")  # type: ignore[call-arg]  # pylint: disable=missing-kwoa
    with pytest.raises(TypeError):
        ai_chat.openai_reply({"model": "gpt-5.4"}, "prompt")  # type: ignore[call-arg]  # pylint: disable=missing-kwoa

    assert not calls
