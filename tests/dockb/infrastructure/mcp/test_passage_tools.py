"""The MCP tool that finds passages by what they are about."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import httpx2
import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from dockb.infrastructure.mcp.auth import _account_id  # pylint: disable=protected-access
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.infrastructure.mcp.tools import mount_tools
from dockb.repositories.passage_repository import FoundParagraph, FoundPassage
from dockb.services.passage_search import BookNotIndexedError


def _passage(number: int, text: str = "Oke sat down.") -> FoundPassage:
    return FoundPassage(f"c{number}", f"Opening {number}", number, [FoundParagraph(f"p{number}", 7, text)])


class _Book:
    """The passages of account 1's document d1, best first."""

    def __init__(self) -> None:
        self.found: list[FoundPassage] | Exception = [_passage(2), _passage(1)]
        self.searches: list[tuple[str, str, str]] = []

    def document_exists(self, document_id: str, owner: str) -> bool:
        return (document_id, owner) == ("d1", "acct-1")

    def find(self, document_id: str, description: str, *, owner: str) -> list[FoundPassage]:
        self.searches.append((document_id, description, owner))
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


@pytest.fixture(name="book")
def _book() -> _Book:
    return _Book()


@pytest.fixture(name="mcp")
def _mcp(book: Any) -> MCPServer:
    server = MCPServer("DockB")
    unused = {name: MagicMock() for name in ("chapter_repo", "documents", "chapters", "utterances", "mentions")}
    mount_tools(server, ManuscriptReaders(search_repo=book, passages=book, **unused))
    return server


@pytest.fixture(name="account")
def _account() -> Iterator[None]:
    token = _account_id.set("acct-1")
    yield
    _account_id.reset(token)


async def _find(mcp: MCPServer, **arguments: Any) -> Any:
    arguments = {"document_id": "d1", "description": "she leaves him", **arguments}
    return (await mcp.call_tool("find_passages", arguments)).structured_content


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_the_passages_are_answered_best_first_with_their_text(mcp: MCPServer, book: _Book) -> None:
    answer = await _find(mcp, description="  she leaves him ")

    assert answer == {
        "items": [
            {
                "chapter": {"id": f"c{n}", "title": f"Opening {n}", "index": n},
                "paragraphs": [{"id": f"p{n}", "index": 7, "text": "Oke sat down."}],
            }
            for n in (2, 1)
        ],
        "total": 2,
        "next_offset": None,
    }
    assert book.searches == [("d1", "she leaves him", "acct-1")]


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_passages_that_do_not_fit_are_answered_from_the_next_offset(mcp: MCPServer, book: _Book) -> None:
    book.found = [_passage(n, "x" * 12_000) for n in range(1, 4)]

    first = await _find(mcp)
    rest = await _find(mcp, offset=first["next_offset"])

    assert [item["chapter"]["id"] for item in first["items"] + rest["items"]] == ["c1", "c2", "c3"]
    assert (first["total"], rest["next_offset"]) == (3, None)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
@pytest.mark.parametrize("description", ["", "  ", "x" * 501])
async def test_a_blank_or_very_long_description_is_refused_before_anything_is_paid_for(
    mcp: MCPServer, book: _Book, description: str
) -> None:
    with pytest.raises(ToolError, match="description"):
        await _find(mcp, description=description)

    assert not book.searches


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_a_book_that_is_not_indexed_is_an_error_that_names_the_setting(mcp: MCPServer, book: _Book) -> None:
    book.found = BookNotIndexedError()

    with pytest.raises(ToolError, match="Index the book every night"):
        await _find(mcp)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
@pytest.mark.parametrize("failure", [httpx2.ConnectError("secret address"), httpx2.ReadTimeout("slow"), RuntimeError("bad embeddings")])
async def test_a_failure_of_openai_is_a_tool_error_without_its_details(mcp: MCPServer, book: _Book, failure: Exception) -> None:
    book.found = failure

    with pytest.raises(ToolError, match="cannot be searched by meaning now") as refused:
        await _find(mcp)

    assert str(failure) not in str(refused.value)


@pytest.mark.asyncio
async def test_another_accounts_book_is_refused_before_anything_is_paid_for(mcp: MCPServer, book: _Book) -> None:
    with pytest.raises(ToolError, match="account"):
        await _find(mcp)
    token = _account_id.set("acct-2")
    with pytest.raises(ToolError, match="no such document"):
        await _find(mcp)
    _account_id.reset(token)

    assert not book.searches


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_a_search_is_logged_without_the_description_or_the_text(mcp: MCPServer, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        async with Client(mcp) as client:
            await client.call_tool("find_passages", {"document_id": "d1", "description": "she leaves him"})
            await client.call_tool("find_passages", {"document_id": "d1", "description": "she leaves " * 100})

    assert "find_passages -> 2 passage(s) of 2" in caplog.text
    for hidden in ("leaves", "Oke", "Opening"):
        assert hidden not in caplog.text
