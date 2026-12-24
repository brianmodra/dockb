"""The log line and the stored row recorded for every OpenAI call."""

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage, TokenCounts, UsagePurpose
from dockb.services.openai_usage import CallAttempt, UsageContext, record_usage, set_usage_store

_LOGGER = "dockb.services.openai_usage"
_CHAT = UsageContext(account_id="acct-1", purpose=UsagePurpose.CHAT)
_ATTRIBUTION = UsageContext(account_id="acct-1", purpose=UsagePurpose.ATTRIBUTION, document_id="d1", chapter_id="c1")

_ATTEMPT = CallAttempt(timeout_seconds=120.0, seconds=7.4)

_COMPLETION_BODY = {
    "service_tier": "default",
    "usage": {
        "prompt_tokens": 1200,
        "completion_tokens": 340,
        "prompt_tokens_details": {"cached_tokens": 1024},
        "completion_tokens_details": {"reasoning_tokens": 90},
    },
}
_RESPONSES_BODY = {
    "service_tier": "flex",
    "usage": {
        "input_tokens": 900,
        "output_tokens": 50,
        "input_tokens_details": {"cached_tokens": 128},
        "output_tokens_details": {"reasoning_tokens": 20},
    },
}


def test_a_chat_completion_reply_logs_its_three_token_counts_and_its_chapter(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        record_usage(_ATTRIBUTION, "gpt-4.1", _COMPLETION_BODY, attempt=_ATTEMPT)

    assert caplog.messages == [
        "OpenAI usage purpose=attribution model=gpt-4.1 prompt_tokens=1200 cached_tokens=1024 completion_tokens=340 "
        "reasoning_tokens=90 seconds=7 service_tier=default chapter=c1"
    ]


def test_a_responses_reply_logs_its_input_and_output_tokens_under_the_same_names(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        record_usage(_CHAT, "gpt-5.4", _RESPONSES_BODY, attempt=_ATTEMPT)

    assert caplog.messages == [
        "OpenAI usage purpose=chat model=gpt-5.4 prompt_tokens=900 cached_tokens=128 completion_tokens=50 "
        "reasoning_tokens=20 seconds=7 service_tier=flex"
    ]


def test_the_usage_line_is_written_at_info_level(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        record_usage(_CHAT, "gpt-5.4", _RESPONSES_BODY, attempt=_ATTEMPT)

    assert [record.levelno for record in caplog.records] == [logging.INFO]


def test_a_chat_completion_reply_is_stored_for_its_account(recorded_usage: list[ModelUsage]) -> None:
    before = datetime.now(timezone.utc)

    record_usage(_ATTRIBUTION, "gpt-4.1", _COMPLETION_BODY, attempt=_ATTEMPT)

    (row,) = recorded_usage
    assert row == ModelUsage(
        occurred_at=row.occurred_at,
        account_id="acct-1",
        purpose=UsagePurpose.ATTRIBUTION,
        model="gpt-4.1",
        service_tier="default",
        tokens=TokenCounts(input_tokens=1200, cached_tokens=1024, output_tokens=340, reasoning_tokens=90),
        document_id="d1",
        chapter_id="c1",
    )
    assert timedelta(0) <= row.occurred_at - before < timedelta(seconds=30)


def test_a_responses_reply_is_stored_with_its_own_names_for_the_counts(recorded_usage: list[ModelUsage]) -> None:
    record_usage(_CHAT, "gpt-5.4", _RESPONSES_BODY, attempt=_ATTEMPT)

    (row,) = recorded_usage
    assert (row.service_tier, row.document_id, row.chapter_id) == ("flex", None, None)
    assert row.tokens == TokenCounts(input_tokens=900, cached_tokens=128, output_tokens=50, reasoning_tokens=20)


@pytest.mark.parametrize(
    "details", [{}, {"prompt_tokens_details": None}, {"completion_tokens_details": "n/a"}, {"prompt_tokens_details": {}}]
)
def test_missing_details_count_as_no_cached_and_no_reasoning_tokens(details: dict[str, Any], recorded_usage: list[ModelUsage]) -> None:
    record_usage(_CHAT, "gpt-4.1", {"usage": {"prompt_tokens": 80, "completion_tokens": 9, **details}}, attempt=_ATTEMPT)

    assert recorded_usage[0].tokens == TokenCounts(input_tokens=80, cached_tokens=0, output_tokens=9, reasoning_tokens=0)


@pytest.mark.parametrize("body", [{}, {"service_tier": None}])
def test_a_reply_that_names_no_tier_is_stored_under_the_tier_asked_for(body: dict[str, Any], recorded_usage: list[ModelUsage]) -> None:
    record_usage(_CHAT, "gpt-4.1", {**body, "usage": {"prompt_tokens": 80, "completion_tokens": 9}}, attempt=_ATTEMPT)

    assert recorded_usage[0].service_tier == "auto"


@pytest.mark.parametrize("body", [{}, {"usage": None}, {"usage": "n/a"}, None, ["not", "an", "object"]])
def test_a_reply_without_a_usage_object_records_nothing_and_does_not_raise(
    body: object, caplog: pytest.LogCaptureFixture, recorded_usage: list[ModelUsage]
) -> None:
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        record_usage(_CHAT, "gpt-5.4", body, attempt=_ATTEMPT)

    assert not caplog.messages
    assert not recorded_usage


@pytest.mark.parametrize("error", [sqlite3.OperationalError("database is locked"), OSError("no space left")])
def test_a_failed_write_is_logged_and_not_raised(error: Exception, caplog: pytest.LogCaptureFixture) -> None:
    class _BrokenStore:  # pylint: disable=too-few-public-methods
        def add_model_usage(self, usage: ModelUsage) -> None:
            raise error

    set_usage_store(_BrokenStore())

    record_usage(_ATTRIBUTION, "gpt-4.1", _COMPLETION_BODY, attempt=_ATTEMPT)

    (failure,) = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert "acct-1" in failure.getMessage()


def test_a_process_without_a_store_warns_that_the_usage_is_not_kept(caplog: pytest.LogCaptureFixture) -> None:
    set_usage_store(None)

    record_usage(_CHAT, "gpt-5.4", _RESPONSES_BODY, attempt=_ATTEMPT)

    assert [record.levelno for record in caplog.records if record.name == _LOGGER and record.levelno > logging.INFO] == [logging.WARNING]


def test_a_reply_that_names_no_tier_is_stored_under_flex_when_flex_was_asked_for(recorded_usage: list[ModelUsage]) -> None:
    record_usage(_CHAT, "gpt-5.4", {"usage": {"input_tokens": 80}}, attempt=CallAttempt(timeout_seconds=900.0, service_tier="flex"))

    assert recorded_usage[0].service_tier == "flex"


@pytest.mark.parametrize(("seconds", "warned"), [(60.0, False), (60.1, True)])
def test_an_answer_that_took_more_than_half_its_timeout_is_a_warning(
    seconds: float, warned: bool, caplog: pytest.LogCaptureFixture, recorded_usage: list[ModelUsage]
) -> None:
    record_usage(_ATTRIBUTION, "gpt-4.1", _COMPLETION_BODY, attempt=CallAttempt(timeout_seconds=120.0, seconds=seconds))

    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == int(warned)
    assert len(recorded_usage) == 1
    for part in (
        ("purpose=attribution", "model=gpt-4.1", "service_tier=default", "seconds=60", "timeout=120", "chapter=c1") if warned else ()
    ):
        assert part in warnings[0]


def test_a_slow_answer_without_a_usage_object_is_a_warning_too(caplog: pytest.LogCaptureFixture) -> None:
    record_usage(_CHAT, "gpt-5.4", {}, attempt=CallAttempt(timeout_seconds=120.0, seconds=100.0))

    assert [record.levelno for record in caplog.records] == [logging.WARNING]
