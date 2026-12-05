"""The token-usage log line written for every OpenAI call."""

import logging

import pytest

from dockb.services.openai_usage import log_usage

_LOGGER = "dockb.services.openai_usage"


def test_a_chat_completion_reply_logs_purpose_model_and_its_three_token_counts(caplog: pytest.LogCaptureFixture) -> None:
    body = {"usage": {"prompt_tokens": 1200, "completion_tokens": 340, "prompt_tokens_details": {"cached_tokens": 1024}}}

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        log_usage("attribution chapter c1", "gpt-4.1", body)

    assert caplog.messages == [
        "OpenAI usage purpose=attribution chapter c1 model=gpt-4.1 prompt_tokens=1200 cached_tokens=1024 completion_tokens=340"
    ]


def test_a_responses_reply_logs_its_input_and_output_tokens_under_the_same_names(caplog: pytest.LogCaptureFixture) -> None:
    body = {"usage": {"input_tokens": 900, "output_tokens": 50, "input_tokens_details": {"cached_tokens": 128}}}

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        log_usage("chat", "gpt-5.4", body)

    assert caplog.messages == ["OpenAI usage purpose=chat model=gpt-5.4 prompt_tokens=900 cached_tokens=128 completion_tokens=50"]


def test_a_reply_without_cache_details_logs_zero_cached_tokens(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        log_usage("mention-judge", "gpt-4.1", {"usage": {"prompt_tokens": 80, "completion_tokens": 9}})

    assert caplog.messages == ["OpenAI usage purpose=mention-judge model=gpt-4.1 prompt_tokens=80 cached_tokens=0 completion_tokens=9"]


@pytest.mark.parametrize("body", [{}, {"usage": None}, {"usage": "n/a"}, None, ["not", "an", "object"]])
def test_a_reply_without_a_usage_object_logs_nothing_and_does_not_raise(body: object, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        log_usage("chat", "gpt-5.4", body)

    assert not caplog.messages


def test_the_usage_line_is_written_at_info_level(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        log_usage("chat", "gpt-5.4", {"usage": {"input_tokens": 1, "output_tokens": 1}})

    assert [record.levelno for record in caplog.records] == [logging.INFO]
