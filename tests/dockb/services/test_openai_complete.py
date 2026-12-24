"""Tests for the chat-completion call shared by the model-backed mention passes."""

import logging
import sqlite3
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage, UsagePurpose
from dockb.services import ai_chat, mentions, openai_usage
from dockb.services.openai_usage import UsageContext, set_usage_store

_JUDGE = UsageContext(account_id="acct-1", purpose=UsagePurpose.MENTION_JUDGE)


class _Response:
    status_code = 200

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
        ("DOCKB_MENTION_JUDGE_MODEL", "gpt-6-luna"),
        ("DOCKB_ATTRIBUTION_MODEL", "gpt-6-luna"),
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

    assert mentions.attribution_model() == "gpt-6-luna"


def test_the_retired_mentions_model_setting_is_ignored(monkeypatch) -> None:
    monkeypatch.delenv("DOCKB_MENTION_JUDGE_MODEL", raising=False)
    monkeypatch.delenv("DOCKB_ATTRIBUTION_MODEL", raising=False)
    monkeypatch.setenv("DOCKB_MENTIONS_MODEL", "gpt-retired")

    assert mentions.mention_judge_model() == "gpt-6-luna"
    assert mentions.attribution_model() == "gpt-6-luna"


def test_each_call_logs_its_usage_under_the_callers_purpose(monkeypatch, caplog: pytest.LogCaptureFixture) -> None:
    _capture_posts(monkeypatch)

    with caplog.at_level(logging.INFO, logger="dockb.services.openai_usage"):
        mentions.openai_complete(
            "prompt",
            usage_context=UsageContext(account_id="acct-1", purpose=UsagePurpose.ATTRIBUTION, chapter_id="c9"),
            model="gpt-4.1-mini",
        )

    assert [r.getMessage() for r in caplog.records if r.name == "dockb.services.openai_usage"] == [
        "OpenAI usage purpose=attribution model=gpt-4.1-mini prompt_tokens=12 cached_tokens=0 completion_tokens=3 "
        "reasoning_tokens=0 seconds=0 service_tier=auto chapter=c9"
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

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1", cache_key="dockb-attribution-d1")  # gitleaks:allow

    assert calls[0]["json"]["prompt_cache_key"] == "dockb-attribution-d1"
    assert "prompt_cache_retention" not in calls[0]["json"]


class _Reply:
    status_code = 200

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


def test_a_refused_answer_fails_the_call_without_quoting_the_refusal(monkeypatch) -> None:
    _answer_with(monkeypatch, {"content": None, "refusal": "I can't help with that."})

    with pytest.raises(RuntimeError, match="^The model refused to answer$"):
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


def _reply_to(usage_context: UsageContext) -> str:
    return ai_chat.openai_reply({"model": "gpt-test"}, "prompt", usage_context=usage_context)


def _complete(usage_context: UsageContext) -> str:
    return mentions.openai_complete("prompt", usage_context=usage_context, model="gpt-test")


_BOTH_CALLS = pytest.mark.parametrize("ask", [_reply_to, _complete])


def _failing_posts(monkeypatch, error: Exception) -> None:
    def post(_url: str, **_kwargs: Any) -> None:
        raise error

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(mentions.httpx2, "post", post)


@_BOTH_CALLS
def test_a_call_that_times_out_leaves_a_row_without_tokens_and_still_fails(
    monkeypatch, recorded_usage: list[ModelUsage], ask: Callable[[UsageContext], str]
) -> None:
    _failing_posts(monkeypatch, httpx2.ReadTimeout("too slow"))
    context = UsageContext(account_id="acct-1", purpose=UsagePurpose.POV, document_id="d1", chapter_id="c9")

    with pytest.raises(httpx2.ReadTimeout):
        ask(context)

    (row,) = recorded_usage
    assert row == ModelUsage(
        occurred_at=row.occurred_at,
        account_id="acct-1",
        purpose=UsagePurpose.POV,
        model="gpt-test",
        service_tier="auto",
        tokens=None,
        document_id="d1",
        chapter_id="c9",
    )


@_BOTH_CALLS
def test_a_timeout_is_a_warning_that_names_the_call_and_that_it_may_be_billed(
    monkeypatch, caplog: pytest.LogCaptureFixture, ask: Callable[[UsageContext], str]
) -> None:
    _failing_posts(monkeypatch, httpx2.ReadTimeout("too slow"))

    with pytest.raises(httpx2.ReadTimeout):
        ask(UsageContext(account_id="acct-1", purpose=UsagePurpose.POV, chapter_id="c9"))

    (warning,) = [record for record in caplog.records if record.name == "dockb.services.openai_usage"]
    assert warning.levelno == logging.WARNING
    for part in ("purpose=pov", "model=gpt-test", "service_tier=auto", "seconds=0", "chapter=c9", "may have been billed"):
        assert part in warning.getMessage()


@_BOTH_CALLS
@pytest.mark.parametrize("error", [httpx2.ConnectTimeout, httpx2.PoolTimeout, httpx2.WriteTimeout, httpx2.ConnectError])
def test_a_call_openai_never_received_whole_leaves_no_row(
    monkeypatch, recorded_usage: list[ModelUsage], ask: Callable[[UsageContext], str], error: type[Exception]
) -> None:
    _failing_posts(monkeypatch, error("no connection"))

    with pytest.raises(error):
        ask(_JUDGE)

    assert not recorded_usage


@_BOTH_CALLS
def test_a_timeout_that_cannot_be_stored_still_fails_as_a_timeout(monkeypatch, ask: Callable[[UsageContext], str]) -> None:
    class _BrokenStore:  # pylint: disable=too-few-public-methods
        def add_model_usage(self, usage: ModelUsage) -> None:
            raise sqlite3.OperationalError("database is locked")

    set_usage_store(_BrokenStore())
    _failing_posts(monkeypatch, httpx2.ReadTimeout("too slow"))

    with pytest.raises(httpx2.ReadTimeout):
        ask(_JUDGE)


class _Refusal:
    """OpenAI's answer to a request with a setting the model does not take."""

    status_code = 400

    def __init__(self, param: str) -> None:
        self._param = param

    def raise_for_status(self) -> None:
        raise RuntimeError(f"400: {self._param}")

    def json(self) -> dict[str, Any]:
        return {"error": {"message": "Unsupported value", "param": self._param, "code": "unsupported_value"}}


def _models_that_refuse(monkeypatch, param: str, *models: str) -> list[dict[str, Any]]:
    """Answer as OpenAI does when *models* do not take *param*, and return the bodies sent."""
    sent: list[dict[str, Any]] = []

    def post(_url: str, *, json: dict[str, Any], **_kwargs: Any) -> _Response | _Refusal:
        sent.append(dict(json))
        return _Refusal(param) if json["model"] in models and param in json else _Response()

    monkeypatch.setattr(mentions.httpx2, "post", post)
    monkeypatch.setattr(mentions, "_models_without_temperature", set())
    return sent


def test_a_model_that_takes_a_temperature_is_asked_for_its_least_random_answer(monkeypatch) -> None:
    sent = _models_that_refuse(monkeypatch, "temperature")

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="old-model")

    assert [body["temperature"] for body in sent] == [0]


def test_a_model_that_refuses_a_temperature_is_asked_again_without_one(monkeypatch, recorded_usage: list[ModelUsage]) -> None:
    sent = _models_that_refuse(monkeypatch, "temperature", "new-model")

    assert mentions.openai_complete("prompt", usage_context=_JUDGE, model="new-model", instructions="the task", cache_key="k") == "{}"

    assert len(sent) == 2
    assert sent[0] == {**sent[1], "temperature": 0}
    assert len(recorded_usage) == 1


def test_the_refusal_is_remembered_for_that_model_only(monkeypatch) -> None:
    sent = _models_that_refuse(monkeypatch, "temperature", "new-model")

    for model in ("new-model", "new-model", "old-model"):
        mentions.openai_complete("prompt", usage_context=_JUDGE, model=model)

    assert [(body["model"], "temperature" in body) for body in sent] == [
        ("new-model", True),
        ("new-model", False),
        ("new-model", False),
        ("old-model", True),
    ]


def test_any_other_refusal_fails_the_call_without_a_second_one(monkeypatch) -> None:
    sent = _models_that_refuse(monkeypatch, "response_format", "new-model")

    with pytest.raises(RuntimeError, match="response_format"):
        mentions.openai_complete("prompt", usage_context=_JUDGE, model="new-model")

    assert len(sent) == 1


def test_a_call_waits_two_minutes_unless_its_caller_allows_longer(monkeypatch) -> None:
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1")
    mentions.openai_complete("prompt", usage_context=_JUDGE, model="gpt-4.1", timeout_seconds=300.0)

    assert [call["timeout"] for call in calls] == [120.0, 300.0]


@_BOTH_CALLS
def test_the_usage_line_tells_how_long_the_call_took(
    monkeypatch, caplog: pytest.LogCaptureFixture, ask: Callable[[UsageContext], str]
) -> None:
    clock = iter([100.0, 131.0])
    monkeypatch.setattr(openai_usage.time, "monotonic", lambda: next(clock))

    class _Answer(_Response):
        def json(self) -> dict[str, Any]:
            return {**super().json(), "output": [{"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}]}

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(mentions.httpx2, "post", lambda _url, **_kwargs: _Answer())

    with caplog.at_level(logging.INFO, logger="dockb.services.openai_usage"):
        ask(_JUDGE)

    assert "seconds=31" in caplog.text
