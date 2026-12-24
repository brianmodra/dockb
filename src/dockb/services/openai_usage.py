"""Records what each OpenAI call used, in the log and in the account store."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

import httpx2

from dockb.infrastructure.accounts.model_usage import ModelUsage, TokenCounts, UsagePurpose

logger = logging.getLogger(__name__)

# The tier OpenAI applies to a call that asks for none.
_DEFAULT_TIER = "auto"


@dataclass(frozen=True)
class UsageContext:
    """Whose call it is, what it is for, and the document and chapter it is about, where they are known."""

    account_id: str
    purpose: UsagePurpose
    document_id: str | None = None
    chapter_id: str | None = None


@dataclass
class CallAttempt:
    """One request to OpenAI: the tier it asks for, how long it may take, and the seconds it took."""

    timeout_seconds: float
    service_tier: str = _DEFAULT_TIER
    seconds: float = 0.0


class ModelUsageStore(Protocol):  # pylint: disable=too-few-public-methods
    """Where usage is kept; AccountStore documents the method."""

    def add_model_usage(self, usage: ModelUsage) -> None:
        """Keep *usage*."""


_usage_store: ModelUsageStore | None = None  # pylint: disable=invalid-name


def set_usage_store(store: ModelUsageStore | None) -> None:
    """Set (or clear) where every OpenAI call of this process records its usage."""
    global _usage_store  # noqa: PLW0603  # pylint: disable=global-statement
    _usage_store = store


def record_usage(context: UsageContext, model: str, body: Any, *, attempt: CallAttempt) -> None:
    """Record the usage reported by one OpenAI reply *body*, from either the Chat Completions or the Responses API.

    The log line names the counts as Chat Completions does, so one search covers every call. An answer that took
    more than half its timeout is a warning, because the timeout needs raising before answers are lost.
    """
    service_tier = (body.get("service_tier") if isinstance(body, dict) else None) or attempt.service_tier
    if attempt.seconds > attempt.timeout_seconds / 2:
        logger.warning(
            "OpenAI took more than half the time allowed: purpose=%s model=%s service_tier=%s seconds=%.0f timeout=%.0f%s",
            context.purpose.value,
            model,
            service_tier,
            attempt.seconds,
            attempt.timeout_seconds,
            _chapter_field(context),
        )
    tokens = _token_counts(body)
    if tokens is None:
        return
    logger.info(
        "OpenAI usage purpose=%s model=%s prompt_tokens=%s cached_tokens=%s completion_tokens=%s "
        "reasoning_tokens=%s seconds=%.0f service_tier=%s%s",
        context.purpose.value,
        model,
        tokens.input_tokens,
        tokens.cached_tokens,
        tokens.output_tokens,
        tokens.reasoning_tokens,
        attempt.seconds,
        service_tier,
        _chapter_field(context),
    )
    _store(context, model, service_tier, tokens)


@contextmanager
def timed_call(context: UsageContext, model: str, attempt: CallAttempt) -> Iterator[None]:
    """Time the one OpenAI call made in the block into *attempt*, and record a timeout before letting it through.

    Only a timeout while waiting for the answer counts, because OpenAI bills nothing for a request it never
    received whole.
    """
    started = time.monotonic()
    try:
        yield
        attempt.seconds = time.monotonic() - started
    except httpx2.ReadTimeout:
        logger.warning(
            "OpenAI call timed out and may have been billed: purpose=%s model=%s service_tier=%s seconds=%.0f%s",
            context.purpose.value,
            model,
            attempt.service_tier,
            time.monotonic() - started,
            _chapter_field(context),
        )
        _store(context, model, attempt.service_tier, None)
        raise


def _chapter_field(context: UsageContext) -> str:
    return f" chapter={context.chapter_id}" if context.chapter_id else ""


def _token_counts(body: Any) -> TokenCounts | None:
    usage = body.get("usage") if isinstance(body, dict) else None
    if not isinstance(usage, dict):
        return None
    return TokenCounts(
        input_tokens=usage.get("prompt_tokens") or usage.get("input_tokens") or 0,
        cached_tokens=_detail(usage, ("prompt_tokens_details", "input_tokens_details"), "cached_tokens"),
        output_tokens=usage.get("completion_tokens") or usage.get("output_tokens") or 0,
        reasoning_tokens=_detail(usage, ("completion_tokens_details", "output_tokens_details"), "reasoning_tokens"),
    )


def _detail(usage: dict[str, Any], groups: tuple[str, str], name: str) -> int:
    """The count *name* from whichever of *groups* the reply has, or 0 when it has neither."""
    for group in groups:
        details = usage.get(group)
        if isinstance(details, dict):
            return details.get(name) or 0
    return 0


def _store(context: UsageContext, model: str, service_tier: str, tokens: TokenCounts | None) -> None:
    """Keep one row; a failure is only logged, because the call has already been paid for."""
    if _usage_store is None:
        logger.warning("No account store is set, so this OpenAI usage is only logged")
        return
    usage = ModelUsage(
        occurred_at=datetime.now(timezone.utc),
        account_id=context.account_id,
        purpose=context.purpose,
        model=model,
        service_tier=service_tier,
        tokens=tokens,
        document_id=context.document_id,
        chapter_id=context.chapter_id,
    )
    try:
        _usage_store.add_model_usage(usage)
    except (sqlite3.Error, OSError):
        logger.exception("Could not store the OpenAI usage %s", usage)
