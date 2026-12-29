"""Embeddings of texts: lists of numbers that are close together when two texts mean similar things."""

from __future__ import annotations

import math
import os
from collections.abc import Iterator, Sequence
from typing import Any

import httpx2

from dockb.services.openai_usage import CallAttempt, UsageContext, record_usage, timed_call

# These are constants and not settings, because embeddings of different models or sizes cannot be compared.
EMBEDDING_MODEL = "text-embedding-3-large"
EMBEDDING_DIMENSIONS = 1024

_KEY_ENV_VAR = "OPENAI_API_KEY"
_TIMEOUT_SECONDS = 60.0

# OpenAI refuses a text of over 8,192 tokens, and a request of over 2,048 texts or 300,000 tokens.
_LONGEST_TEXT = 8_000
_MOST_TEXTS = 2_048
_MOST_CHARACTERS = 200_000


def embed_texts(texts: Sequence[str], usage_context: UsageContext) -> list[list[float]]:
    """The embedding of each of *texts*, in their order; a very long text is embedded by its start."""
    return [embedding for batch in _batches(texts) for embedding in _embed_batch(batch, usage_context)]


def _batches(texts: Sequence[str]) -> Iterator[list[str]]:
    batch: list[str] = []
    characters = 0
    for text in texts:
        sent = text[:_LONGEST_TEXT]
        if batch and (len(batch) == _MOST_TEXTS or characters + len(sent) > _MOST_CHARACTERS):
            yield batch
            batch, characters = [], 0
        batch.append(sent)
        characters += len(sent)
    if batch:
        yield batch


def _embed_batch(texts: list[str], usage_context: UsageContext) -> list[list[float]]:
    attempt = CallAttempt(timeout_seconds=_TIMEOUT_SECONDS)
    with timed_call(usage_context, EMBEDDING_MODEL, attempt):
        response = httpx2.post(
            "https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {os.environ.get(_KEY_ENV_VAR, '')}"},
            json={"model": EMBEDDING_MODEL, "dimensions": EMBEDDING_DIMENSIONS, "input": texts},
            timeout=_TIMEOUT_SECONDS,
        )
    response.raise_for_status()
    body = response.json()
    record_usage(usage_context, EMBEDDING_MODEL, body, attempt=attempt)
    embeddings = {item["index"]: item["embedding"] for item in body["data"]}
    if set(embeddings) != set(range(len(texts))) or not all(map(_is_embedding, embeddings.values())):
        raise RuntimeError("OpenAI's embeddings do not match the texts it was sent")
    return [embeddings[index] for index in range(len(texts))]


def _is_embedding(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) == EMBEDDING_DIMENSIONS
        and all(isinstance(number, (int, float)) and math.isfinite(number) for number in value)
    )
