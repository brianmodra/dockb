"""The limit on how many tool calls one prompt's token can make (``README_mcp_auth.md`` §4)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import MagicMock

import httpx2
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult
from starlette.applications import Starlette

from dockb.infrastructure.mcp.app import create_mcp_app
from dockb.infrastructure.mcp.prompt_tokens import MAX_TOOL_CALLS, PromptTokenIssuer, ToolCallAllowance


@pytest.fixture(name="readers")
def _readers() -> MagicMock:
    readers = MagicMock()
    readers.documents.list_all.return_value = []
    return readers


@pytest.fixture(name="issuer")
def _issuer() -> PromptTokenIssuer:
    return PromptTokenIssuer(ttl_seconds=60)


@asynccontextmanager
async def _serving(issuer: PromptTokenIssuer, readers: Any) -> AsyncIterator[Starlette]:
    app = create_mcp_app(issuer, allowed_hosts=["127.0.0.1:*"], readers=readers)
    async with app.router.lifespan_context(app):
        yield app


@asynccontextmanager
async def _session(app: Starlette, token: str) -> AsyncIterator[ClientSession]:
    http_client = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://127.0.0.1:8001",
        headers={"Authorization": f"Bearer {token}"},
    )
    async with streamable_http_client("http://127.0.0.1:8001/mcp", http_client=http_client) as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            yield session


async def _call(session: ClientSession, tool: str = "list_documents", arguments: dict[str, Any] | None = None) -> CallToolResult:
    result = await session.call_tool(tool, arguments or {})
    assert isinstance(result, CallToolResult)
    return result


def _is_refused(result: CallToolResult) -> bool:
    return bool(result.is_error) and "no tool calls left" in result.content[0].text  # type: ignore[union-attr]


def test_one_prompt_may_make_thirty_calls() -> None:
    assert MAX_TOOL_CALLS == 30


def test_an_allowance_runs_out_and_stays_out() -> None:
    allowance = ToolCallAllowance(2)

    assert [allowance.take() for _ in range(4)] == [True, True, False, False]


def test_a_token_keeps_one_allowance_and_shares_it_with_no_other(issuer: PromptTokenIssuer) -> None:
    first, second = issuer.mint("prompt-1", "acct-1"), issuer.mint("prompt-1", "acct-1")

    assert issuer.allowance_of(first) is not None
    assert issuer.allowance_of(first) is issuer.allowance_of(first)
    assert issuer.allowance_of(first) is not issuer.allowance_of(second)


def test_an_invalid_token_has_no_allowance(issuer: PromptTokenIssuer) -> None:
    expired = PromptTokenIssuer(ttl_seconds=-1)

    assert issuer.allowance_of("not-a-token") is None
    assert issuer.allowance_of(issuer.mint("prompt-1", "acct-1")[:-1] + "x") is None
    assert expired.allowance_of(expired.mint("prompt-1", "acct-1")) is None


@pytest.mark.asyncio
async def test_a_call_past_the_limit_reads_nothing_and_says_what_to_do(issuer: PromptTokenIssuer, readers: MagicMock) -> None:
    async with _serving(issuer, readers) as app, _session(app, issuer.mint("prompt-1", "acct-1")) as session:
        answers = [await _call(session) for _ in range(MAX_TOOL_CALLS)]
        assert not any(answer.is_error for answer in answers)
        readers.reset_mock()

        refused = await _call(session)

    assert _is_refused(refused)
    assert "may be incomplete" in refused.content[0].text  # type: ignore[union-attr]
    assert readers.mock_calls == []


@pytest.mark.asyncio
async def test_a_new_session_does_not_renew_the_calls_but_a_new_prompt_does(issuer: PromptTokenIssuer, readers: MagicMock) -> None:
    token = issuer.mint("prompt-1", "acct-1")
    async with _serving(issuer, readers) as app:
        async with _session(app, token) as session:
            for _ in range(MAX_TOOL_CALLS):
                await _call(session)
        async with _session(app, token) as session:
            assert _is_refused(await _call(session))
        async with _session(app, issuer.mint("prompt-2", "acct-1")) as session:
            assert not (await _call(session)).is_error


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [("no_such_tool", {}), ("list_documents", {"offset": -1}), ("get_chapter", {"document_id": "d1", "chapter_id": "none"})],
    ids=["unknown tool", "invalid arguments", "failed call"],
)
async def test_a_call_that_fails_counts(issuer: PromptTokenIssuer, readers: MagicMock, tool: str, arguments: dict[str, Any]) -> None:
    async with _serving(issuer, readers) as app, _session(app, issuer.mint("prompt-1", "acct-1")) as session:
        for _ in range(MAX_TOOL_CALLS):
            answer = await _call(session, tool, arguments)
            assert answer.is_error and not _is_refused(answer)

        assert _is_refused(await _call(session))


@pytest.mark.asyncio
async def test_listing_the_tools_does_not_count(issuer: PromptTokenIssuer, readers: MagicMock) -> None:
    async with _serving(issuer, readers) as app, _session(app, issuer.mint("prompt-1", "acct-1")) as session:
        for _ in range(MAX_TOOL_CALLS + 1):
            await session.list_tools()

        assert not (await _call(session)).is_error


@pytest.mark.asyncio
async def test_a_refusal_is_logged_with_its_prompt(issuer: PromptTokenIssuer, readers: MagicMock, caplog: pytest.LogCaptureFixture) -> None:
    async with _serving(issuer, readers) as app, _session(app, issuer.mint("prompt-1", "acct-1")) as session:
        for _ in range(MAX_TOOL_CALLS):
            await _call(session)
        with caplog.at_level(logging.WARNING, logger="dockb.infrastructure.mcp.app"):
            await _call(session)

    assert [record.getMessage() for record in caplog.records if record.name == "dockb.infrastructure.mcp.app"] == [
        "MCP call refused: prompt prompt-1 has made all its 30 calls"
    ]
