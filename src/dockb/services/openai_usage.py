"""One log line per OpenAI call, naming what the call was for and the tokens it was billed."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def log_usage(purpose: str, model: str, body: Any) -> None:
    """Log the token usage of one OpenAI reply *body*, from either the Chat Completions or the Responses API.

    Chat Completions names its counts ``prompt_tokens`` and ``completion_tokens``,
    the Responses API ``input_tokens`` and ``output_tokens``; both are logged
    under the Chat Completions names so one search covers every call.
    """
    usage = body.get("usage") if isinstance(body, dict) else None
    if not isinstance(usage, dict):
        return
    prompt_tokens = usage.get("prompt_tokens", usage.get("input_tokens", 0))
    completion_tokens = usage.get("completion_tokens", usage.get("output_tokens", 0))
    details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    cached_tokens = details.get("cached_tokens", 0) if isinstance(details, dict) else 0
    logger.info(
        "OpenAI usage purpose=%s model=%s prompt_tokens=%s cached_tokens=%s completion_tokens=%s",
        purpose,
        model,
        prompt_tokens,
        cached_tokens,
        completion_tokens,
    )
