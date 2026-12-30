"""The MCP tools that list an account's documents and their chapters."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock

import pytest
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from dockb.infrastructure.mcp.auth import _account_id  # pylint: disable=protected-access
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.infrastructure.mcp.tools import mount_tools


def _document_row(document_id: str, title: str) -> dict[str, Any]:
    return {
        "id": document_id,
        "title": title,
        "author": "A. Writer",
        "narrative_perspective": "",
        "dialogue_quotes": "double",
        "header_name": "",
        "nightly_attribution": False,
        "nightly_pov_analysis": False,
        "nightly_passage_index": False,
        "nightly_voice_analysis": False,
        "pov_suggestions": False,
    }


def _chapter_row(chapter_id: str, index: int, title: str, category: str = "Chapter") -> dict[str, Any]:
    names = {"act": "", "pov": "", "pov_id": "", "first_name": "", "surname": "", "nicknames": []}
    return {"id": chapter_id, "title": title, "category": category, "index": index, "word_count": 7, "mentions": [], "spoken": [], **names}


class _Books:
    """Two accounts' documents and chapters, read as the services read them."""

    def __init__(self) -> None:
        self.documents = {
            "acct-1": [_document_row("d1", "The Long Road"), _document_row("d2", "The Short Road")],
            "acct-2": [_document_row("d3", "The Other Road")],
        }
        self.chapters = {"d1": [_chapter_row("c1", 0, "Opening 1"), _chapter_row("k1", 1, "Karakas", "Character")]}
        self.counted: list[str] = []

    def list_all(self, *, owner: str) -> list[dict[str, Any]]:
        return self.documents.get(owner, [])

    def get_info(self, document_id: str, *, owner: str) -> dict[str, int] | None:
        self.counted.append(document_id)
        return {"word_count": 100} if self.document_exists(document_id, owner) else None

    def document_exists(self, document_id: str, owner: str) -> bool:
        return any(row["id"] == document_id for row in self.list_all(owner=owner))

    def list_by_document(self, document_id: str, *, owner: str) -> list[dict[str, Any]]:
        return self.chapters.get(document_id, []) if self.document_exists(document_id, owner) else []


@pytest.fixture(name="books")
def _books() -> _Books:
    return _Books()


@pytest.fixture(name="mcp")
def _mcp(books: _Books) -> MCPServer:
    server = MCPServer("DockB")
    readers: Any = {"passages": MagicMock(), "documents": books, "search_repo": books, "chapters": books}
    mount_tools(server, ManuscriptReaders(chapter_repo=MagicMock(), utterances=MagicMock(), mentions=MagicMock(), **readers))
    return server


@pytest.fixture(name="account")
def _account() -> Iterator[None]:
    token = _account_id.set("acct-1")
    yield
    _account_id.reset(token)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_list_documents_answers_only_the_accounts_documents(mcp: MCPServer) -> None:
    answer = (await mcp.call_tool("list_documents", {})).structured_content

    assert [item["document"] for item in answer["items"]] == [
        {"id": "d1", "title": "The Long Road"},
        {"id": "d2", "title": "The Short Road"},
    ]
    assert [item["word_count"] for item in answer["items"]] == [100, 100]
    assert (answer["total"], answer["next_offset"]) == (2, None)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_list_documents_counts_the_words_only_of_the_documents_it_answers(mcp: MCPServer, books: _Books) -> None:
    books.documents["acct-1"] = [_document_row(f"d{number}", "x" * 1000) for number in range(100)]

    answer = (await mcp.call_tool("list_documents", {"offset": 10})).structured_content

    assert answer["total"] == 100
    assert answer["next_offset"] == 10 + len(answer["items"]) < 100
    assert len(books.counted) <= len(answer["items"]) + 1


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_list_chapters_answers_the_chapters_in_order(mcp: MCPServer) -> None:
    answer = (await mcp.call_tool("list_chapters", {"document_id": "d1"})).structured_content

    assert [(item["chapter"], item["category"]) for item in answer["items"]] == [
        ({"id": "c1", "title": "Opening 1", "index": 0}, "Chapter"),
        ({"id": "k1", "title": "Karakas", "index": 1}, "Character"),
    ]
    assert (answer["total"], answer["next_offset"]) == (2, None)

    second = (await mcp.call_tool("list_chapters", {"document_id": "d1", "offset": 1})).structured_content
    assert [item["chapter"]["id"] for item in second["items"]] == ["k1"]


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_a_document_without_chapters_is_not_an_unknown_document(mcp: MCPServer) -> None:
    answer = (await mcp.call_tool("list_chapters", {"document_id": "d2"})).structured_content

    assert answer == {"items": [], "total": 0, "next_offset": None}


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_another_accounts_chapters_are_refused_like_an_unknown_documents(mcp: MCPServer) -> None:
    messages = []
    for document_id in ("d3", "missing"):
        with pytest.raises(ToolError, match="no such document") as raised:
            await mcp.call_tool("list_chapters", {"document_id": document_id})
        messages.append(str(raised.value))

    assert messages[0] == messages[1]


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "arguments"), [("list_documents", {}), ("list_chapters", {"document_id": "d1"})])
async def test_a_token_without_an_account_lists_nothing(mcp: MCPServer, tool: str, arguments: dict[str, str]) -> None:
    with pytest.raises(ToolError, match="account"):
        await mcp.call_tool(tool, arguments)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_listings_are_logged_by_ids_and_counts(mcp: MCPServer, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("DEBUG"):
        await mcp.call_tool("list_documents", {})
        await mcp.call_tool("list_chapters", {"document_id": "d1"})

    assert "list_documents -> 2 document(s) of 2" in caplog.text
    assert "list_chapters -> 2 chapter(s) of 2" in caplog.text
    assert "Road" not in caplog.text
    assert "Karakas" not in caplog.text
