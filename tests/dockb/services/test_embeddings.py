"""Tests for the embedding call: its request, its batches and the answers it refuses."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage, UsagePurpose
from dockb.services import embeddings
from dockb.services.embeddings import EMBEDDING_DIMENSIONS, embed_texts
from dockb.services.openai_usage import UsageContext, set_usage_store

CONTEXT = UsageContext(account_id="acct-1", purpose=UsagePurpose.PASSAGE_EMBEDDING, document_id="d1", chapter_id="c1")


def _vector(first: float) -> list[float]:
    return [first] + [0.0] * (EMBEDDING_DIMENSIONS - 1)


def _embeddings_by_length(texts: list[str]) -> list[dict[str, Any]]:
    return [{"index": i, "embedding": _vector(len(text))} for i, text in enumerate(texts)]


class _OpenAI:
    """Answers each request with *answer* of its texts, and keeps the requests."""

    def __init__(self, answer: Callable[[list[str]], list[dict[str, Any]]] = _embeddings_by_length, status: int = 200) -> None:
        self.requests: list[dict[str, Any]] = []
        self._answer = answer
        self._status = status

    def post(self, url: str, **kwargs: Any) -> httpx2.Response:
        """Stand in for ``httpx2.post``."""
        self.requests.append({"url": url, **kwargs})
        body = {"data": self._answer(kwargs["json"]["input"]), "usage": {"prompt_tokens": 7, "total_tokens": 7}}
        return httpx2.Response(self._status, json=body, request=httpx2.Request("POST", url))

    def inputs(self) -> list[list[str]]:
        """The texts of each request."""
        return [request["json"]["input"] for request in self.requests]


@pytest.fixture(name="serve")
def _serve(monkeypatch: pytest.MonkeyPatch) -> Callable[[_OpenAI], _OpenAI]:
    monkeypatch.setenv("OPENAI_API_KEY", "key-1")

    def serve(server: _OpenAI) -> _OpenAI:
        monkeypatch.setattr(embeddings.httpx2, "post", server.post)
        return server

    return serve


def test_the_request_names_the_model_and_the_size(serve) -> None:
    server = serve(_OpenAI())

    embed_texts(["a storm"], CONTEXT)

    [request] = server.requests
    assert request["url"] == "https://api.openai.com/v1/embeddings"
    assert request["headers"] == {"Authorization": "Bearer key-1"}
    assert request["json"] == {"model": "text-embedding-3-large", "dimensions": 1024, "input": ["a storm"]}
    assert request["timeout"] > 0


def test_each_text_gets_its_own_embedding_when_the_answer_is_out_of_order(serve) -> None:
    serve(_OpenAI(lambda texts: _embeddings_by_length(texts)[::-1]))

    assert embed_texts(["a", "bbb", "cc"], CONTEXT) == [_vector(1), _vector(3), _vector(2)]


def test_no_texts_make_no_call(serve) -> None:
    server = serve(_OpenAI())

    assert embed_texts([], CONTEXT) == []
    assert not server.requests


def test_many_texts_are_sent_in_several_requests_and_answered_in_order(serve) -> None:
    server = serve(_OpenAI())
    texts = ["x" * (i % 7 + 1) for i in range(5_000)]

    vectors = embed_texts(texts, CONTEXT)

    assert max(map(len, server.inputs())) <= 2_048
    assert [vector[0] for vector in vectors] == [len(text) for text in texts]


def test_long_texts_are_divided_by_their_length_too(serve) -> None:
    server = serve(_OpenAI())

    embed_texts(["x" * 7_000] * 60, CONTEXT)

    assert max(sum(map(len, texts)) for texts in server.inputs()) <= 200_000
    assert sum(map(len, server.inputs())) == 60


def test_a_text_too_long_for_the_model_is_embedded_by_its_start(serve) -> None:
    server = serve(_OpenAI())

    embed_texts(["y" + "x" * 50_000], CONTEXT)

    assert server.inputs() == [["y" + "x" * 7_999]]


@pytest.mark.parametrize(
    "answer",
    [
        lambda texts: _embeddings_by_length(texts)[:-1],
        lambda texts: [{"index": 0, "embedding": _vector(1)} for _ in texts],
        lambda texts: [{"index": i, "embedding": [0.5] * 3072} for i, _ in enumerate(texts)],
        lambda texts: [{"index": i, "embedding": _vector(math.nan)} for i, _ in enumerate(texts)],
        lambda texts: [{"index": i, "embedding": ["0.1"] * EMBEDDING_DIMENSIONS} for i, _ in enumerate(texts)],
    ],
    ids=["one too few", "the same index twice", "another size", "not a number", "text"],
)
def test_an_answer_that_does_not_fit_the_texts_is_refused(serve, monkeypatch, answer) -> None:
    server = _OpenAI(answer)
    serve(server)
    # httpx2 refuses to write NaN as JSON, although a server can send it.
    monkeypatch.setattr(httpx2.Response, "json", lambda self: {"data": answer(server.inputs()[-1])})
    monkeypatch.setattr(server, "_answer", lambda texts: [])

    with pytest.raises(RuntimeError, match="embeddings"):
        embed_texts(["a", "b"], CONTEXT)


def test_an_error_status_is_raised(serve) -> None:
    serve(_OpenAI(status=500))

    with pytest.raises(httpx2.HTTPStatusError):
        embed_texts(["a"], CONTEXT)


def test_every_request_records_its_usage_under_the_callers_context(serve) -> None:
    serve(_OpenAI())
    recorded: list[ModelUsage] = []

    class _Store:  # pylint: disable=too-few-public-methods
        def add_model_usage(self, usage: ModelUsage) -> None:
            """Keep *usage*."""
            recorded.append(usage)

    set_usage_store(_Store())
    try:
        embed_texts(["x" * 7_000] * 60, CONTEXT)
    finally:
        set_usage_store(None)

    assert len(recorded) == 3
    assert {(u.account_id, u.purpose, u.model, u.document_id, u.chapter_id) for u in recorded} == {
        ("acct-1", UsagePurpose.PASSAGE_EMBEDDING, "text-embedding-3-large", "d1", "c1")
    }
    assert recorded[0].tokens is not None and recorded[0].tokens.input_tokens == 7
