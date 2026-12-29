"""The MCP tools that find passages by what they are about."""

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
from dockb.services.passage_search import BookNotIndexedError, ParagraphNotIndexedError


def _passage(number: int, text: str = "Oke sat down.") -> FoundPassage:
    return FoundPassage(f"c{number}", f"Opening {number}", number, [FoundParagraph(f"p{number}", 7, text)])


class _Book:
    """The passages of account 1's document d1, best first."""

    def __init__(self) -> None:
        self.found: list[FoundPassage] | Exception = [_passage(2), _passage(1)]
        self.searches: list[tuple[str, ...]] = []

    def document_exists(self, document_id: str, owner: str) -> bool:
        return (document_id, owner) == ("d1", "acct-1")

    def find(self, document_id: str, description: str, *, owner: str) -> list[FoundPassage]:
        self.searches.append((document_id, description, owner))
        if isinstance(self.found, Exception):
            raise self.found
        return self.found

    def find_related(self, document_id: str, chapter_id: str, paragraph_id: str, *, owner: str) -> list[FoundPassage]:
        self.searches.append((document_id, chapter_id, paragraph_id, owner))
        if isinstance(self.found, Exception):
            raise self.found
        return self.found

    def list_by_document(self, document_id: str, owner: str) -> list[dict[str, Any]]:
        return [{"id": "c5", "title": "Opening 5", "index": 5}] if self.document_exists(document_id, owner) else []


@pytest.fixture(name="book")
def _book() -> _Book:
    return _Book()


@pytest.fixture(name="mcp")
def _mcp(book: Any) -> MCPServer:
    server = MCPServer("DockB")
    unused = {name: MagicMock() for name in ("documents", "chapters", "utterances", "mentions")}
    mount_tools(server, ManuscriptReaders(search_repo=book, chapter_repo=book, passages=book, **unused))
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


async def _find_related(mcp: MCPServer, **arguments: Any) -> Any:
    arguments = {"document_id": "d1", "chapter_id": "c5", "paragraph_id": "p9", **arguments}
    return (await mcp.call_tool("find_related_passages", arguments)).structured_content


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_related_passages_have_the_shape_of_found_ones_and_are_paged(mcp: MCPServer, book: _Book) -> None:
    assert await _find_related(mcp) == await _find(mcp)
    assert book.searches[0] == ("d1", "c5", "p9", "acct-1")

    book.found = [_passage(n, "x" * 12_000) for n in range(1, 4)]
    first = await _find_related(mcp)
    rest = await _find_related(mcp, offset=first["next_offset"])
    assert [item["chapter"]["id"] for item in first["items"] + rest["items"]] == ["c1", "c2", "c3"]


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
@pytest.mark.parametrize(
    ("failure", "message"), [(BookNotIndexedError(), "Index the book every night"), (ParagraphNotIndexedError(), "paragraph")]
)
async def test_related_passages_of_unindexed_text_are_an_error_that_says_why(
    mcp: MCPServer, book: _Book, failure: Exception, message: str
) -> None:
    book.found = failure

    with pytest.raises(ToolError, match=message):
        await _find_related(mcp)


@pytest.mark.asyncio
async def test_another_accounts_or_documents_chapter_has_no_related_passages(mcp: MCPServer, book: _Book) -> None:
    with pytest.raises(ToolError, match="account"):
        await _find_related(mcp)
    token = _account_id.set("acct-2")
    with pytest.raises(ToolError, match="no such document"):
        await _find_related(mcp)
    _account_id.reset(token)
    token = _account_id.set("acct-1")
    with pytest.raises(ToolError, match="no such chapter"):
        await _find_related(mcp, chapter_id="c-elsewhere")
    _account_id.reset(token)

    assert not book.searches


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_a_related_search_is_logged_without_text(mcp: MCPServer, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        await _find_related(mcp)

    assert "find_related_passages -> 2 passage(s) of 2" in caplog.text
    for hidden in ("Oke", "Opening"):
        assert hidden not in caplog.text


@pytest.mark.asyncio
async def test_the_caller_is_told_to_leave_out_passages_that_share_only_characters(mcp: MCPServer) -> None:
    [tool] = [tool for tool in await mcp.list_tools() if tool.name == "find_related_passages"]

    assert "share only characters" in (tool.description or "")
