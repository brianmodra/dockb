"""The tier, the retries and the time limit of the AI calls nobody is waiting for."""

from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage, UsagePurpose
from dockb.services.ai_chat import openai_reply
from dockb.services.flex_calls import (
    FLEX,
    STANDARD,
    ModelBusyError,
    OutOfQuotaError,
    TierNotOfferedError,
    after_hours_timeout_seconds,
    reply_after_hours,
)
from dockb.services.openai_usage import UsageContext

_POV = UsageContext(account_id="acct-1", purpose=UsagePurpose.POV, chapter_id="c1")


class _OpenAI:
    """Plays *outcomes* in turn, an exception or a reply, and records what was asked and how long was waited."""

    def __init__(self, *outcomes: Exception | str) -> None:
        self._outcomes = list(outcomes)
        self.tiers: list[str] = []
        self.timeouts: list[float] = []
        self.waits: list[float] = []

    def send(self, tier: str, timeout_seconds: float) -> str:
        self.tiers.append(tier)
        self.timeouts.append(timeout_seconds)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def ask(self) -> str:
        return reply_after_hours(self.send, sleep=self.waits.append)


@pytest.fixture(autouse=True)
def _default_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCKB_FLEX", raising=False)
    monkeypatch.delenv("DOCKB_AFTER_HOURS_TIMEOUT_SECONDS", raising=False)


def test_a_call_nobody_waits_for_asks_for_flex_and_gets_fifteen_minutes() -> None:
    openai = _OpenAI("answer")

    assert openai.ask() == "answer"
    assert (openai.tiers, openai.timeouts, openai.waits) == ([FLEX], [900.0], [])


def test_a_busy_flex_is_asked_again_after_growing_waits() -> None:
    openai = _OpenAI(ModelBusyError("busy"), ModelBusyError("busy"), ModelBusyError("busy"), "answer")

    assert openai.ask() == "answer"
    assert openai.tiers == [FLEX] * 4
    assert openai.waits == [5.0, 10.0, 20.0]


def test_after_three_retries_the_call_is_made_on_standard_without_another_wait() -> None:
    openai = _OpenAI(*[ModelBusyError("busy")] * 4, "answer")

    assert openai.ask() == "answer"
    assert openai.tiers == [FLEX] * 4 + [STANDARD]
    assert openai.waits == [5.0, 10.0, 20.0]
    assert set(openai.timeouts) == {900.0}


def test_the_next_call_tries_flex_again() -> None:
    openai = _OpenAI(*[ModelBusyError("busy")] * 4, "first", "second")

    openai.ask()
    openai.ask()

    assert openai.tiers[-1] == FLEX


@pytest.mark.parametrize(("asked", "waited"), [(12.0, 12.0), (0.0, 0.0), (7200.0, 60.0)])
def test_a_retry_waits_as_long_as_openai_asks_but_at_most_a_minute(asked: float, waited: float) -> None:
    openai = _OpenAI(ModelBusyError("busy", retry_after=asked), "answer")

    openai.ask()

    assert openai.waits == [waited]


@pytest.mark.parametrize("error", [httpx2.ReadTimeout("too slow"), TierNotOfferedError("no flex")])
def test_a_timeout_or_a_model_without_flex_goes_to_standard_at_once(error: Exception) -> None:
    openai = _OpenAI(error, "answer")

    assert openai.ask() == "answer"
    assert (openai.tiers, openai.waits) == ([FLEX, STANDARD], [])


def test_a_busy_standard_is_asked_three_more_times_and_then_fails() -> None:
    openai = _OpenAI(TierNotOfferedError("no flex"), *[ModelBusyError("busy")] * 4)

    with pytest.raises(ModelBusyError):
        openai.ask()

    assert openai.tiers == [FLEX] + [STANDARD] * 4


@pytest.mark.parametrize("error", [OutOfQuotaError("no credit"), RuntimeError("bad request"), httpx2.ConnectError("offline")])
def test_any_other_failure_fails_the_call_at_once(error: Exception) -> None:
    openai = _OpenAI(error)

    with pytest.raises(type(error)):
        openai.ask()

    assert openai.tiers == [FLEX]


def test_a_timeout_on_standard_fails_the_call() -> None:
    openai = _OpenAI(httpx2.ReadTimeout("too slow"), httpx2.ReadTimeout("too slow"))

    with pytest.raises(httpx2.ReadTimeout):
        openai.ask()

    assert openai.tiers == [FLEX, STANDARD]


@pytest.mark.parametrize("setting", ["false", "FALSE", "0", "no", " off "])
def test_flex_can_be_turned_off(setting: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKB_FLEX", setting)
    openai = _OpenAI("answer")

    openai.ask()

    assert (openai.tiers, openai.timeouts) == ([STANDARD], [900.0])


@pytest.mark.parametrize("setting", ["", "  ", "true", "1"])
def test_flex_is_on_unless_turned_off(setting: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKB_FLEX", setting)
    openai = _OpenAI("answer")

    openai.ask()

    assert openai.tiers == [FLEX]


@pytest.mark.parametrize(("setting", "seconds"), [("", 900.0), (" 300 ", 300.0)])
def test_the_time_limit_is_a_setting(setting: str, seconds: float, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKB_AFTER_HOURS_TIMEOUT_SECONDS", setting)

    assert after_hours_timeout_seconds() == seconds


@pytest.mark.parametrize("setting", ["0", "-5", "soon", "1.5"])
def test_a_time_limit_that_is_no_positive_whole_number_is_refused(setting: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKB_AFTER_HOURS_TIMEOUT_SECONDS", setting)

    with pytest.raises(ValueError, match="DOCKB_AFTER_HOURS_TIMEOUT_SECONDS"):
        after_hours_timeout_seconds()


class _Reply:
    def __init__(self, status_code: int = 200, error: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self.text = ""
        self._error = error

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict[str, Any]:
        if self._error is not None:
            return {"error": self._error}
        return {
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}],
        }


_Answering = Callable[[_Reply | Exception], list[dict[str, Any]]]


@pytest.fixture(name="answering")
def _answering(monkeypatch: pytest.MonkeyPatch) -> _Answering:
    """Have OpenAI answer every call with one reply, and collect what each call sent."""

    def install(reply: _Reply | Exception) -> list[dict[str, Any]]:
        calls: list[dict[str, Any]] = []

        def post(_url: str, **kwargs: Any) -> _Reply:
            calls.append(kwargs)
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        monkeypatch.setattr(httpx2, "post", post)
        return calls

    return install


def test_a_flex_call_names_its_tier_and_waits_as_long_as_it_is_told(answering: _Answering) -> None:
    calls = answering(_Reply())

    openai_reply({"model": "m"}, "prompt", usage_context=_POV, service_tier=FLEX, timeout_seconds=900.0)

    assert (calls[0]["json"]["service_tier"], calls[0]["timeout"]) == ("flex", 900.0)


def test_a_call_somebody_waits_for_names_no_tier_and_waits_two_minutes(answering: _Answering) -> None:
    calls = answering(_Reply())

    openai_reply({"model": "m"}, "prompt", usage_context=_POV)

    assert "service_tier" not in calls[0]["json"]
    assert calls[0]["timeout"] == 120.0


def test_a_flex_timeout_is_stored_under_flex(answering: _Answering, recorded_usage: list[ModelUsage]) -> None:
    answering(httpx2.ReadTimeout("too slow"))

    with pytest.raises(httpx2.ReadTimeout):
        openai_reply({"model": "m"}, "prompt", usage_context=_POV, service_tier=FLEX, timeout_seconds=900.0)

    assert [(row.service_tier, row.tokens) for row in recorded_usage] == [("flex", None)]


_BUSY = {"code": "resource_unavailable", "message": "Try later"}


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize(
    ("headers", "retry_after"),
    [({}, None), ({"retry-after": "7"}, 7.0), ({"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"}, None), ({"retry-after": "-1"}, None)],
)
def test_a_busy_answer_carries_how_long_to_wait(
    status: int, headers: dict[str, str], retry_after: float | None, answering: _Answering
) -> None:
    answering(_Reply(status, _BUSY, headers))

    with pytest.raises(ModelBusyError) as raised:
        openai_reply({"model": "m"}, "prompt", usage_context=_POV)

    assert raised.value.retry_after == retry_after


@pytest.mark.parametrize(
    ("status", "error", "expected"),
    [
        (429, {"code": "insufficient_quota", "message": "You exceeded your current quota"}, OutOfQuotaError),
        (400, {"code": None, "param": None, "message": "Invalid service_tier argument"}, TierNotOfferedError),
        (400, {"code": None, "param": "input", "message": "Too long"}, RuntimeError),
        (500, {"code": "server_error", "message": "Oops"}, RuntimeError),
    ],
)
def test_the_other_refusals_are_told_apart(status: int, error: dict[str, Any], expected: type[Exception], answering: _Answering) -> None:
    answering(_Reply(status, error))

    with pytest.raises(RuntimeError) as raised:
        openai_reply({"model": "m"}, "prompt", usage_context=_POV, service_tier=FLEX)

    assert raised.type is expected
