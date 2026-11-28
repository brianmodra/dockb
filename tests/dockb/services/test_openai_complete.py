"""Tests for the chat-completion call shared by the model-backed mention passes."""

from typing import Any

from dockb.services import mentions


class _Response:
    def raise_for_status(self) -> None:
        """Accept the response."""

    def json(self) -> dict[str, Any]:
        return {"choices": [{"message": {"content": "{}"}}]}


def _capture_posts(monkeypatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def post(url: str, **kwargs: Any) -> _Response:
        calls.append({"url": url, **kwargs})
        return _Response()

    monkeypatch.setattr(mentions.httpx2, "post", post)
    return calls


def test_the_mentions_model_defaults_to_gpt_4_1(monkeypatch) -> None:
    monkeypatch.delenv("DOCKB_MENTIONS_MODEL", raising=False)
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt")

    assert calls[0]["json"]["model"] == "gpt-4.1"


def test_the_mentions_model_follows_its_environment_override(monkeypatch) -> None:
    monkeypatch.setenv("DOCKB_MENTIONS_MODEL", "gpt-4o-mini")
    calls = _capture_posts(monkeypatch)

    mentions.openai_complete("prompt")

    assert calls[0]["json"]["model"] == "gpt-4o-mini"
