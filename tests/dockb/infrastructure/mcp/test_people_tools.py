"""The MCP tools that say who is mentioned and who speaks."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from dockb.infrastructure.mcp.auth import _account_id  # pylint: disable=protected-access
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.infrastructure.mcp.tools import mount_tools
from dockb.models.utterance import PlacedUtterance, SpeakerEdge, UtteranceRecord
from dockb.services.word_match import word_pattern


def _quote(number: int, chapter: int, speaker: str) -> PlacedUtterance:
    edge = SpeakerEdge(character_id=speaker, title=None, method="name", confidence=1.0)
    record = UtteranceRecord(f"u{number}", f"p{number}", 1, f"Murder {number}", "hash", (edge,))
    return PlacedUtterance(f"c{chapter}", f"Opening {chapter}", chapter, number, record)


def _person(character_id: str, title: str, first_name: str) -> dict[str, Any]:
    return {"id": character_id, "title": title, "first_name": first_name, "middle_names": [], "surname": "Karakas", "nicknames": []}


class _Book:
    """One account's document, read as the repositories read it."""

    def __init__(self) -> None:
        self.quotes = [_quote(1, 1, "k1"), _quote(2, 1, "k2"), _quote(3, 2, "k1")]
        self.patterns: list[str | None] = []

    def document_exists(self, document_id: str, owner: str) -> bool:
        return document_id in ("d1", "d2") and owner == "acct-1"

    def list_by_document(self, document_id: str, owner: str) -> list[dict[str, str | int]]:
        assert self.document_exists(document_id, owner)
        return [{"id": "c1", "title": "Opening 1", "index": 1}] if document_id == "d1" else []

    def character_directory(self, document_id: str, owner: str) -> list[dict[str, Any]]:
        assert self.document_exists(document_id, owner)
        return [_person("k1", "Detective", "Tobias"), _person("k2", "Sister", "Mina")]

    def paragraph_states(self, owner: str, *, chapter_id: str | None = None) -> list[dict[str, Any]]:
        assert (owner, chapter_id) == ("acct-1", "c1")
        return [{"id": "p1", "index": 0, "state": 3, "mentions": ["k2"]}, {"id": "p2", "index": 1, "state": 1, "mentions": []}]

    def list_placed_utterances(
        self, document_id: str, *, owner: str, chapter_id: str | None = None, pattern: str | None = None
    ) -> list[PlacedUtterance]:
        assert self.document_exists(document_id, owner)
        self.patterns.append(pattern)
        return [quote for quote in self.quotes if chapter_id in (None, quote.chapter_id)]


@pytest.fixture(name="book")
def _book() -> _Book:
    return _Book()


@pytest.fixture(name="mcp")
def _mcp(book: Any) -> MCPServer:
    server = MCPServer("DockB")
    unused = {name: MagicMock() for name in ("documents", "chapters", "passages")}
    mount_tools(server, ManuscriptReaders(chapter_repo=book, search_repo=book, mentions=book, utterances=book, **unused))
    return server


@pytest.fixture(name="account")
def _account() -> Iterator[None]:
    token = _account_id.set("acct-1")
    yield
    _account_id.reset(token)


async def _answer(mcp: MCPServer, tool: str, **arguments: Any) -> Any:
    return (await mcp.call_tool(tool, {"document_id": "d1", **arguments})).structured_content


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_list_mentions_answers_every_paragraph(mcp: MCPServer) -> None:
    answer = await _answer(mcp, "list_mentions", chapter_id="c1")

    chapter = {"id": "c1", "title": "Opening 1", "index": 1}
    assert answer == {
        "items": [
            {"chapter": chapter, "paragraph": {"id": "p1", "index": 0}, "mentions": [{"id": "k2", "title": "Sister"}], "checked": True},
            {"chapter": chapter, "paragraph": {"id": "p2", "index": 1}, "mentions": [], "checked": False},
        ],
        "total": 2,
        "next_offset": None,
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_list_quotes_answers_the_quotes_of_one_chapter(mcp: MCPServer) -> None:
    answer = await _answer(mcp, "list_quotes", chapter_id="c1")

    assert [(item["quote"]["text"], item["speaker"]["title"]) for item in answer["items"]] == [
        ("Murder 1", "Detective"),
        ("Murder 2", "Sister"),
    ]
    assert (answer["total"], answer["next_offset"]) == (2, None)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_find_quotes_answers_only_what_the_character_says(mcp: MCPServer, book: _Book) -> None:
    everything = await _answer(mcp, "find_quotes", character="Tobias")
    assert [item["quote"]["id"] for item in everything["items"]] == ["u1", "u3"]
    assert [item["chapter"]["id"] for item in everything["items"]] == ["c1", "c2"]

    rest = await _answer(mcp, "find_quotes", character="k1", text="murder", offset=1)
    assert ([item["quote"]["id"] for item in rest["items"]], rest["total"]) == (["u3"], 2)
    assert book.patterns == [None, word_pattern("murder")]


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_find_quotes_refuses_nobody_several_people_and_blank_text(mcp: MCPServer, book: _Book) -> None:
    with pytest.raises(ToolError, match="no such character"):
        await mcp.call_tool("find_quotes", {"document_id": "d1", "character": "Nobody"})
    for text in (" ", "x" * 501):
        with pytest.raises(ToolError, match="text"):
            await mcp.call_tool("find_quotes", {"document_id": "d1", "character": "k1", "text": text})
    several = await mcp.call_tool("find_quotes", {"document_id": "d1", "character": "Karakas"})

    assert several.is_error is True
    assert "Sister" in several.content[0].text
    assert not book.patterns


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
@pytest.mark.parametrize("tool", ["list_mentions", "list_quotes"])
async def test_a_chapter_outside_the_document_is_refused(mcp: MCPServer, tool: str) -> None:
    for arguments in ({"document_id": "d2", "chapter_id": "c1"}, {"document_id": "d1", "chapter_id": "missing"}):
        with pytest.raises(ToolError, match="no such chapter"):
            await mcp.call_tool(tool, arguments)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [("list_mentions", {"chapter_id": "c1"}), ("list_quotes", {"chapter_id": "c1"}), ("find_quotes", {"character": "k1"})],
)
async def test_another_accounts_people_are_refused(mcp: MCPServer, tool: str, arguments: dict[str, str]) -> None:
    with pytest.raises(ToolError, match="account"):
        await mcp.call_tool(tool, {"document_id": "d1", **arguments})

    token = _account_id.set("acct-2")
    with pytest.raises(ToolError, match="no such document"):
        await mcp.call_tool(tool, {"document_id": "d1", **arguments})
    _account_id.reset(token)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_people_calls_are_logged_without_text_or_names(mcp: MCPServer, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        async with Client(mcp) as client:
            await client.call_tool("list_mentions", {"document_id": "d1", "chapter_id": "c1"})
            await client.call_tool("list_quotes", {"document_id": "d1", "chapter_id": "c1"})
            for character in ("Tobias", "Karakas", "Nobody"):
                await client.call_tool("find_quotes", {"document_id": "d1", "character": character, "text": "murder"})

    for logged in ("list_mentions -> 2 paragraph(s) of 2", "list_quotes -> 2 quote(s) of 2", "find_quotes -> 2 quote(s) of 2"):
        assert logged in caplog.text
    for hidden in ("urder", "Tobias", "Karakas", "Nobody", "Detective", "Sister"):
        assert hidden not in caplog.text
