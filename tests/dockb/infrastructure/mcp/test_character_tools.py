"""The MCP tools that find a character and say who they are."""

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
from dockb.services.chapter_front_matter import CharacterAttributes


def _row(character_id: str, title: str, first_name: str, surname: str = "Karakas") -> dict[str, Any]:
    return {"id": character_id, "title": title, "first_name": first_name, "middle_names": [], "surname": surname, "nicknames": []}


class _Cast:
    """The characters of one account's document, read as the repositories and services read them."""

    def __init__(self) -> None:
        self.directory = [_row("k1", "Detective", "Tobias"), _row("k2", "Sister", "Mina"), _row("k3", "Mina", "Omar", "Aziz")]
        self.attributes = {
            "k1": CharacterAttributes("Tobias", ["Jan"], "Karakas", ["Tobi"], 41, "Brisbane", "male"),
            "k2": CharacterAttributes(),
        }
        self.descriptions = {"k1": {"role": "Lead detective", "occupation": "Police Sergeant"}}

    def document_exists(self, document_id: str, owner: str) -> bool:
        return (document_id, owner) == ("d1", "acct-1")

    def character_directory(self, document_id: str, owner: str) -> list[dict[str, Any]]:
        return self.directory if self.document_exists(document_id, owner) else []

    def character_attributes(self, chapter_id: str, *, owner: str) -> CharacterAttributes | None:
        return self.attributes.get(chapter_id) if owner == "acct-1" else None

    def character_descriptions(self, document_id: str, owner: str) -> dict[str, dict[str, str]]:
        return self.descriptions if self.document_exists(document_id, owner) else {}


@pytest.fixture(name="mcp")
def _mcp() -> MCPServer:
    cast: Any = _Cast()
    server = MCPServer("DockB")
    unused = {name: MagicMock() for name in ("documents", "utterances", "mentions", "passages")}
    mount_tools(server, ManuscriptReaders(chapter_repo=cast, search_repo=cast, chapters=cast, **unused))
    return server


@pytest.fixture(name="account")
def _account() -> Iterator[None]:
    token = _account_id.set("acct-1")
    yield
    _account_id.reset(token)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_find_character_answers_everybody_the_name_fits(mcp: MCPServer) -> None:
    by_surname = (await mcp.call_tool("find_character", {"document_id": "d1", "character": "karakas"})).structured_content
    assert by_surname == {
        "items": [{"character": {"id": "k1", "title": "Detective"}}, {"character": {"id": "k2", "title": "Sister"}}],
        "total": 2,
        "next_offset": None,
    }

    by_title_and_name = (await mcp.call_tool("find_character", {"document_id": "d1", "character": "Mina"})).structured_content
    assert [item["character"]["id"] for item in by_title_and_name["items"]] == ["k2", "k3"]

    rest = (await mcp.call_tool("find_character", {"document_id": "d1", "character": "Mina", "offset": 1})).structured_content
    assert ([item["character"]["id"] for item in rest["items"]], rest["total"]) == (["k3"], 2)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_find_character_answers_no_items_for_a_name_that_fits_nobody(mcp: MCPServer) -> None:
    answer = (await mcp.call_tool("find_character", {"document_id": "d1", "character": "Nobody"})).structured_content

    assert answer == {"items": [], "total": 0, "next_offset": None}


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
@pytest.mark.parametrize("character", ["k1", "detective", "Tobias Karakas"])
async def test_get_character_says_who_the_character_is(mcp: MCPServer, character: str) -> None:
    answer = (await mcp.call_tool("get_character", {"document_id": "d1", "character": character})).structured_content

    assert answer == {
        "items": [
            {
                "character": {"id": "k1", "title": "Detective"},
                "names": {"first_name": "Tobias", "middle_names": ["Jan"], "surname": "Karakas", "nicknames": ["Tobi"]},
                "age": 41,
                "location": "Brisbane",
                "gender": "male",
                "role": "Lead detective",
                "occupation": "Police Sergeant",
            }
        ],
        "total": 1,
        "next_offset": None,
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_get_character_answers_null_and_empty_text_for_what_is_not_set(mcp: MCPServer) -> None:
    answer = (await mcp.call_tool("get_character", {"document_id": "d1", "character": "k2"})).structured_content

    item = answer["items"][0]
    assert (item["age"], item["gender"]) == (None, None)
    assert (item["location"], item["role"], item["occupation"]) == ("", "", "")


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_get_character_refuses_nobody_and_lists_several(mcp: MCPServer) -> None:
    with pytest.raises(ToolError, match="no such character"):
        await mcp.call_tool("get_character", {"document_id": "d1", "character": "Nobody"})

    several = await mcp.call_tool("get_character", {"document_id": "d1", "character": "Karakas"})
    assert several.is_error is True
    assert all(listed in several.content[0].text for listed in ("k1", "Detective", "k2", "Sister"))


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["find_character", "get_character"])
async def test_another_accounts_characters_are_refused(mcp: MCPServer, tool: str) -> None:
    with pytest.raises(ToolError, match="account"):
        await mcp.call_tool(tool, {"document_id": "d1", "character": "k1"})

    token = _account_id.set("acct-2")
    with pytest.raises(ToolError, match="no such document"):
        await mcp.call_tool(tool, {"document_id": "d1", "character": "k1"})
    _account_id.reset(token)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_character_calls_are_logged_without_names(mcp: MCPServer, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        async with Client(mcp) as client:
            for character in ("Tobias", "Karakas", "Nobody"):
                await client.call_tool("find_character", {"document_id": "d1", "character": character})
                await client.call_tool("get_character", {"document_id": "d1", "character": character})

    assert "get_character -> k1" in caplog.text
    assert "find_character -> 2 character(s) of 2" in caplog.text
    for hidden in ("Tobias", "Karakas", "Nobody", "Detective", "Sister", "Brisbane", "Lead"):
        assert hidden not in caplog.text
