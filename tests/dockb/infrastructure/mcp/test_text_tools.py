"""The MCP tools that read a chapter and find text."""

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
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.services.word_match import word_pattern


def _chapter() -> Chapter:
    chapter = Chapter(id="c1", title="Opening 1", pov="k1")
    paragraph = Paragraph(id="p1")
    sentence = Sentence()
    for token_id, text, space in (("t1", "“Murder!”", " "), ("t2", "Cooper", " "), ("t3", "said.", "")):
        sentence.tokens.append(Token(id=token_id, text=text, trailing_ws=space))
    paragraph.sentences.append(sentence)
    chapter.paragraphs.append(paragraph)
    return chapter


class _Book:
    """One account's document, read as the repositories read it."""

    def __init__(self) -> None:
        self.patterns: list[str] = []

    @staticmethod
    def _owns(owner: str) -> bool:
        return owner == "acct-1"

    def document_exists(self, document_id: str, owner: str) -> bool:
        return document_id in ("d1", "d2") and self._owns(owner)

    def list_by_document(self, document_id: str, owner: str) -> list[dict[str, str | int]]:
        return [{"id": "c1", "title": "Opening 1", "index": 4}] if document_id == "d1" and self._owns(owner) else []

    def load(self, chapter_id: str, owner: str) -> Chapter | None:
        return _chapter() if chapter_id == "c1" and self._owns(owner) else None

    def character_directory(self, document_id: str, owner: str) -> list[dict[str, Any]]:
        assert document_id == "d1" and self._owns(owner)
        return [{"id": "k1", "title": "Karakas"}, {"id": "k2", "title": "Cooper"}]

    def chapter_mentions(self, chapter_id: str, owner: str) -> dict[str, list[str]]:
        assert chapter_id == "c1" and self._owns(owner)
        return {"p1": ["k2"]}

    def token_names(self, owner: str, *, chapter_id: str) -> dict[str, str]:
        assert chapter_id == "c1" and self._owns(owner)
        return {"t2": "Cooper"}

    def list_utterances(self, chapter_id: str, *, owner: str) -> list[UtteranceRecord]:
        assert chapter_id == "c1" and self._owns(owner)
        speaker = SpeakerEdge(character_id="k1", title="Karakas", method="rule", confidence=0.9)
        return [UtteranceRecord("u1", "p1", 0, "Murder!", "hash", (speaker,))]

    def utterance_tokens(self, chapter_id: str, *, owner: str) -> dict[str, list[str]]:
        assert chapter_id == "c1" and self._owns(owner)
        return {"u1": ["t1"]}

    def find_paragraphs_matching(self, document_id: str, pattern: str, owner: str) -> list[dict[str, Any]]:
        assert self.document_exists(document_id, owner)
        self.patterns.append(pattern)
        return [{"chapter_id": "c1", "chapter_title": "Opening 1", "chapter_index": 4, "id": "p1", "index": 0}]


@pytest.fixture(name="book")
def _book() -> _Book:
    return _Book()


@pytest.fixture(name="mcp")
def _mcp(book: Any) -> MCPServer:
    server = MCPServer("DockB")
    mount_tools(
        server,
        ManuscriptReaders(
            chapter_repo=book,
            search_repo=book,
            mentions=book,
            utterances=book,
            documents=MagicMock(),
            chapters=MagicMock(),
            passages=MagicMock(),
        ),
    )
    return server


@pytest.fixture(name="account")
def _account() -> Iterator[None]:
    token = _account_id.set("acct-1")
    yield
    _account_id.reset(token)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_get_chapter_answers_the_canonical_file_with_its_markup(mcp: MCPServer) -> None:
    answer = (await mcp.call_tool("get_chapter", {"document_id": "d1", "chapter_id": "c1"})).structured_content

    assert answer == {
        "items": [
            {
                "chapter": {"id": "c1", "title": "Opening 1", "index": 4},
                "markdown": (
                    "---\nid: c1\ntitle: Opening 1\ncategory: Chapter\npov: Karakas\n---\n\n"
                    '<span data-par-id="p1" data-mentions="Cooper">\n'
                    '<span speaker="Karakas" utterance="u1">“Murder!”</span> <span character="Cooper">Cooper</span> said.\n'
                    "</span>\n"
                ),
            }
        ],
        "total": 1,
        "next_offset": None,
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_a_chapter_outside_the_document_is_refused_like_an_unknown_one(mcp: MCPServer) -> None:
    messages = []
    for arguments in ({"document_id": "d2", "chapter_id": "c1"}, {"document_id": "d1", "chapter_id": "missing"}):
        with pytest.raises(ToolError, match="no such chapter") as raised:
            await mcp.call_tool("get_chapter", arguments)
        messages.append(str(raised.value))

    assert messages[0] == messages[1]


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_find_text_answers_the_chapters_and_paragraphs_by_the_word_filters_rule(mcp: MCPServer, book: _Book) -> None:
    answer = (await mcp.call_tool("find_text", {"document_id": "d1", "text": "It's  murder"})).structured_content

    assert answer == {
        "items": [{"chapter": {"id": "c1", "title": "Opening 1", "index": 4}, "paragraphs": [{"id": "p1", "index": 0}]}],
        "total": 1,
        "next_offset": None,
    }
    assert book.patterns == [word_pattern("It's  murder")]


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
@pytest.mark.parametrize("text", ["", "  \n", "x" * 501])
async def test_find_text_refuses_blank_or_very_long_text(mcp: MCPServer, book: _Book, text: str) -> None:
    with pytest.raises(ToolError, match="text"):
        await mcp.call_tool("find_text", {"document_id": "d1", "text": text})

    assert not book.patterns


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "arguments"), [("get_chapter", {"chapter_id": "c1"}), ("find_text", {"text": "murder"})])
async def test_another_accounts_text_is_refused(mcp: MCPServer, tool: str, arguments: dict[str, str]) -> None:
    with pytest.raises(ToolError, match="account"):
        await mcp.call_tool(tool, {"document_id": "d1", **arguments})

    token = _account_id.set("acct-2")
    with pytest.raises(ToolError, match="no such document"):
        await mcp.call_tool(tool, {"document_id": "d1", **arguments})
    _account_id.reset(token)


@pytest.mark.asyncio
@pytest.mark.usefixtures("account")
async def test_text_calls_are_logged_without_text_or_names(mcp: MCPServer, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("INFO"):
        async with Client(mcp) as client:
            await client.call_tool("get_chapter", {"document_id": "d1", "chapter_id": "c1"})
            await client.call_tool("find_text", {"document_id": "d1", "text": "murder"})
            await client.call_tool("find_text", {"document_id": "d1", "text": "murder" * 100})

    assert "find_text -> 1 chapter(s) of 1" in caplog.text
    assert "get_chapter -> next_offset None of 1 paragraph(s)" in caplog.text
    for hidden in ("urder", "Cooper", "Karakas"):
        assert hidden not in caplog.text
