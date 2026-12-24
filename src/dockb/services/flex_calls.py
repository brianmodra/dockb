"""AI calls nobody is waiting for: on OpenAI's flex tier, at half the price, or on standard when flex refuses."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from itertools import count

import httpx2

logger = logging.getLogger(__name__)

FLEX = "flex"
# OpenAI's own name for the tier of a call that asks for none.
STANDARD = "auto"

_FLEX_ENV_VAR = "DOCKB_FLEX"
_FALSE_VALUES = {"0", "false", "no", "off"}
_TIMEOUT_ENV_VAR = "DOCKB_AFTER_HOURS_TIMEOUT_SECONDS"
_DEFAULT_TIMEOUT_SECONDS = 900

_MOST_RETRIES = 3
_FIRST_WAIT_SECONDS = 5.0
# One worker runs all the after-hours work, so a long wait would hold up every job behind this one.
_LONGEST_WAIT_SECONDS = 60.0


class ModelBusyError(RuntimeError):
    """OpenAI has no room for the call now; *retry_after* is the seconds it asks to wait, when it says."""

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class OutOfQuotaError(RuntimeError):
    """The OpenAI account has no credit left, which neither waiting nor another tier changes."""


class TierNotOfferedError(RuntimeError):
    """The model does not run on the tier the call asked for."""


def flex_enabled() -> bool:
    """Whether calls nobody waits for ask for flex."""
    return os.environ.get(_FLEX_ENV_VAR, "").strip().lower() not in _FALSE_VALUES


def after_hours_timeout_seconds() -> float:
    """How long one call that nobody waits for may take."""
    text = os.environ.get(_TIMEOUT_ENV_VAR, "").strip()
    if not text:
        return _DEFAULT_TIMEOUT_SECONDS
    seconds = int(text) if text.isdecimal() else 0
    if seconds < 1:
        raise ValueError(f"{_TIMEOUT_ENV_VAR} must be a positive whole number, not {text!r}")
    return seconds


def reply_after_hours(send: Callable[[str, float], str], *, sleep: Callable[[float], None] = time.sleep) -> str:
    """The reply of *send*, which is given a tier and a timeout in seconds: flex first, and standard when flex fails it.

    A flex call that timed out is not sent to flex again, because OpenAI may bill each attempt although its
    answer is lost.
    """
    timeout_seconds = after_hours_timeout_seconds()
    if flex_enabled():
        try:
            return _reply_with_retries(send, FLEX, timeout_seconds, sleep)
        except (ModelBusyError, TierNotOfferedError, httpx2.ReadTimeout) as exc:
            logger.warning("Flex did not answer (%s), so the call is made at the standard price", type(exc).__name__)
    return _reply_with_retries(send, STANDARD, timeout_seconds, sleep)


def _reply_with_retries(send: Callable[[str, float], str], tier: str, timeout_seconds: float, sleep: Callable[[float], None]) -> str:
    for retries in count():
        try:
            return send(tier, timeout_seconds)
        except ModelBusyError as exc:
            if retries == _MOST_RETRIES:
                raise
            wait = _FIRST_WAIT_SECONDS * 2**retries if exc.retry_after is None else exc.retry_after
            sleep(min(wait, _LONGEST_WAIT_SECONDS))
    raise AssertionError("unreachable")
