"""Whose word the manuscript API takes for a caller's address."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from dockb.mcp_server import servers

_ENV_VAR = "DOCKB_TRUSTED_PROXIES"


async def _say_who_is_calling(scope: Any, receive: Any, send: Any) -> None:
    client = Request(scope).client
    await PlainTextResponse(client.host if client else "")(scope, receive, send)


def _address_seen(peer: str, forwarded_for: str) -> str:
    """Return the caller's address as the API sees it, for a request that arrives from *peer*."""
    api_server, _ = servers(_say_who_is_calling, _say_who_is_calling, public_port=0)
    api_server.config.load()
    sent: list[Any] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Any) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"x-forwarded-for", forwarded_for.encode())],
        "client": (peer, 50000),
        "server": ("127.0.0.1", 8000),
    }
    asyncio.run(api_server.config.loaded_app(scope, receive, send))
    return b"".join(message.get("body", b"") for message in sent).decode()


@pytest.mark.parametrize("setting", [None, "", "  "])
def test_a_forwarded_address_is_ignored_unless_a_proxy_is_named(monkeypatch, setting: str | None) -> None:
    """Otherwise any program on the machine could choose its own address for the login throttle."""
    monkeypatch.delenv(_ENV_VAR, raising=False)
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    if setting is not None:
        monkeypatch.setenv(_ENV_VAR, setting)

    assert _address_seen("127.0.0.1", "203.0.113.7") == "127.0.0.1"


def test_a_named_proxy_says_who_is_calling(monkeypatch) -> None:
    monkeypatch.setenv(_ENV_VAR, "127.0.0.1, 10.1.0.0/16")

    assert _address_seen("127.0.0.1", "203.0.113.7") == "203.0.113.7"
    assert _address_seen("127.0.0.1", "203.0.113.7, 10.1.2.3") == "203.0.113.7"


def test_a_caller_cannot_forge_an_address_through_a_named_proxy(monkeypatch) -> None:
    """The proxy appends the address it saw, so what the caller wrote comes before it."""
    monkeypatch.setenv(_ENV_VAR, "127.0.0.1")

    assert _address_seen("127.0.0.1", "198.51.100.1, 203.0.113.7") == "203.0.113.7"


def test_a_caller_that_is_not_the_named_proxy_is_not_believed(monkeypatch) -> None:
    monkeypatch.setenv(_ENV_VAR, "10.1.2.3")

    assert _address_seen("127.0.0.1", "203.0.113.7") == "127.0.0.1"


@pytest.mark.parametrize("setting", ["*", "0.0.0.0/0", "::/0", "my-proxy", "127.0.0.1, nginx"])
def test_a_setting_that_trusts_everyone_or_names_no_address_stops_the_server(monkeypatch, setting: str) -> None:
    monkeypatch.setenv(_ENV_VAR, setting)

    with pytest.raises(ValueError, match=_ENV_VAR):
        servers(_say_who_is_calling, _say_who_is_calling, public_port=0)
