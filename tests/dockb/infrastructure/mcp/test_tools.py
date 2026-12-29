"""The MCP tools: mounting, the account subject, and their answers."""

import json
from typing import Any
from unittest.mock import MagicMock

import pytest
from mcp import Client
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from dockb.infrastructure.mcp.auth import _account_id  # pylint: disable=protected-access
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.infrastructure.mcp.tools import mount_tools
from dockb.services.response_limit import MAX_RESPONSE_CHARS


class _StubSearchRepo:
    """The search repository: rows to return, and the calls they answered."""

    def __init__(
        self,
        rows: list[dict[str, Any]] | None = None,
        exists: bool = True,
        directory: list[dict[str, object]] | None = None,
        owner: str | None = None,
    ) -> None:
        self.rows = rows if rows is not None else []
        self.exists = exists
        self.owner = owner
        self.directory = directory or []
        self.calls: list[dict[str, Any]] = []

    def document_exists(self, document_id: str, owner: str) -> bool:  # pylint: disable=unused-argument
        return self.exists and self.owner in (None, owner)

    def character_directory(self, document_id: str, owner: str) -> list[dict[str, object]]:  # pylint: disable=unused-argument
        return self.directory

    def match_paragraphs(  # pylint: disable=unused-argument
        self,
        document_id: str,
        owner: str,
        *,
        compiled: tuple[str, dict[str, Any]],
        include_characters: bool,
    ) -> list[dict[str, object]]:
        self.calls.append({"where": compiled[0], "params": compiled[1], "include_characters": include_characters})
        return self.rows


def _murder_row() -> dict[str, Any]:
    return {
        "id": "p1",
        "layout_kind": "quoted",
        "layout_variant": "reading",
        "index": 0,
        "chapter_id": "c1",
        "chapter_title": "Opening 1",
        "chapter_index": 4,
        "sentences": [{"id": "s1", "text": "The murder was discovered."}],
        "mentions": [{"id": "k1", "title": "Karakas"}],
    }


@pytest.fixture()
def repos():
    return_fixture = {"search": _StubSearchRepo()}
    chapter_repo = MagicMock()
    return_fixture["chapter"] = chapter_repo
    return (chapter_repo, return_fixture["search"])


def _readers(chapter_repo: Any, search_repo: Any) -> ManuscriptReaders:
    return ManuscriptReaders(
        chapter_repo=chapter_repo,
        search_repo=search_repo,
        documents=MagicMock(),
        chapters=MagicMock(),
        utterances=MagicMock(),
        mentions=MagicMock(),
        passages=MagicMock(),
    )


def _mount(repos, search_repo) -> MCPServer:
    chapter_repo, _ = repos
    mcp = MCPServer("DockB")
    mount_tools(mcp, _readers(chapter_repo, search_repo))
    return mcp


@pytest.mark.asyncio
async def test_mounting_registers_the_manuscript_tools() -> None:
    mcp = MCPServer("DockB")
    mount_tools(mcp, _readers(MagicMock(), _StubSearchRepo()))

    names = [tool.name for tool in await mcp.list_tools()]
    assert names == [
        "list_documents",
        "list_chapters",
        "get_chapter",
        "find_text",
        "find_character",
        "get_character",
        "find_paragraphs",
        "find_passages",
        "find_related_passages",
        "list_mentions",
        "list_quotes",
        "find_quotes",
    ]


@pytest.mark.asyncio
async def test_find_paragraphs_schema_describes_the_criteria_tree() -> None:
    """The caller sees the leaf shapes, the and/or group, and each required key."""
    mcp = MCPServer("DockB")
    mount_tools(mcp, _readers(MagicMock(), _StubSearchRepo()))

    tools = {tool.name: tool for tool in await mcp.list_tools()}
    criteria = tools["find_paragraphs"].input_schema["properties"]["criteria"]
    defs = tools["find_paragraphs"].input_schema["$defs"]

    mapping = criteria["discriminator"]["mapping"]
    assert set(mapping) == {"word", "text", "character", "criteria"}

    word_def = defs[mapping["word"].rsplit("/", 1)[-1]]
    assert set(word_def["required"]) == {"type", "word"}

    text_def = defs[mapping["text"].rsplit("/", 1)[-1]]
    assert set(text_def["required"]) == {"type", "text"}

    character_def = defs[mapping["character"].rsplit("/", 1)[-1]]
    assert set(character_def["required"]) == {"type", "character"}

    group_def = defs[mapping["criteria"].rsplit("/", 1)[-1]]
    assert set(group_def["required"]) == {"type", "op", "criteria"}
    assert group_def["properties"]["op"]["enum"] == ["and", "or"]
    assert group_def["properties"]["criteria"]["type"] == "array"

    # and the description steers a single-word search away from the text leaf
    description = tools["find_paragraphs"].description
    assert "single word" in description
    # a match shares words and names; the description must not give a worked
    # example that reads as "this match is the paragraph where the answer is"
    assert "finds out" not in description
    assert "candidate" in description


@pytest.mark.asyncio
async def test_find_paragraphs_description_states_the_reading_order() -> None:
    """The caller is told how to compare matches: chapter position, then paragraph position."""
    mcp = MCPServer("DockB")
    mount_tools(mcp, _readers(MagicMock(), _StubSearchRepo()))

    tools = {tool.name: tool for tool in await mcp.list_tools()}
    description = tools["find_paragraphs"].description

    assert "reading order" in description
    assert "chapter.index" in description
    assert "paragraph.index" in description


@pytest.mark.asyncio
async def test_find_paragraphs_refuses_a_criteria_outside_the_tree(repos) -> None:
    """A shape with no leaf behind it is an error the caller can read and correct."""
    mcp = _mount(repos, _StubSearchRepo())
    token = _account_id.set("acct-1")

    with pytest.raises(ToolError, match="criteria"):
        await mcp.call_tool("find_paragraphs", {"document_id": "d1", "criteria": {"words": ["murdered"]}})
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_find_paragraphs_answers_a_nested_criteria_tree(repos) -> None:
    """The tree reaches the database compiled: groups nest, leaves become parameters."""
    _chapter, search_repo = repos
    mcp = _mount(repos, search_repo)
    token = _account_id.set("acct-1")

    found = await mcp.call_tool(
        "find_paragraphs",
        {
            "document_id": "d1",
            "criteria": {
                "type": "criteria",
                "op": "and",
                "criteria": [
                    {"type": "text", "text": "murder"},
                    {"type": "word", "word": "discovered"},
                ],
            },
        },
    )
    assert found.is_error is False
    assert search_repo.calls[0]["where"] == "((toLower(text) CONTAINS $p0) AND (text =~ $p1))"

    either = await mcp.call_tool(
        "find_paragraphs",
        {
            "document_id": "d1",
            "criteria": {
                "type": "criteria",
                "op": "or",
                "criteria": [
                    {"type": "word", "word": "zebra"},
                    {"type": "word", "word": "discovered"},
                ],
            },
        },
    )
    assert either.is_error is False
    assert search_repo.calls[1]["where"] == "((text =~ $p0) OR (text =~ $p1))"
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_find_paragraphs_refuses_an_unknown_document(repos) -> None:
    """A guessed document id is an error the caller can read, not a silent empty answer."""
    mcp = _mount(repos, _StubSearchRepo(exists=False))
    token = _account_id.set("acct-1")

    with pytest.raises(ToolError, match="no such document"):
        await mcp.call_tool("find_paragraphs", {"document_id": "jeremiah", "criteria": {"type": "word", "word": "murder"}})
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_tool_calls_are_logged_by_ids_and_counts_without_words_names_or_text(repos, caplog) -> None:
    _chapter, search_repo = repos
    search_repo.rows = [_murder_row()]
    search_repo.directory = [
        {"id": "k1", "title": "Karakas", "first_name": "Kiral", "middle_names": [], "surname": "Karakas", "nicknames": []}
    ]
    mcp = _mount(repos, search_repo)
    token = _account_id.set("acct-1")

    with caplog.at_level("INFO", logger="dockb.infrastructure.mcp.tools"):
        await mcp.call_tool("find_paragraphs", {"document_id": "d1", "criteria": {"type": "word", "word": "murder"}})

    messages = [record.getMessage() for record in caplog.records]
    assert any("find_paragraphs <-" in message and "d1" in message for message in messages)
    assert any("find_paragraphs -> 1 paragraph(s)" in message for message in messages)
    assert "murder" not in caplog.text
    assert "Karakas" not in caplog.text
    assert "Kiral" not in caplog.text
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_find_paragraphs_answers_the_selection(repos) -> None:
    _chapter, search_repo = repos
    search_repo.rows = [_murder_row()]
    mcp = _mount(repos, search_repo)
    token = _account_id.set("acct-1")

    found = await mcp.call_tool("find_paragraphs", {"document_id": "d1", "criteria": {"type": "word", "word": "murder"}})

    assert found is not None
    assert found.is_error is False
    assert found.structured_content == {
        "items": [
            {
                "chapter": {"id": "c1", "title": "Opening 1", "index": 4},
                "paragraph": {"id": "p1", "index": 0},
                "layout": {"kind": "quoted", "variant": "reading"},
                "sentences": [{"id": "s1", "index": 0, "text": "The murder was discovered."}],
                "mentions": [{"id": "k1", "title": "Karakas"}],
                "matched_sentence_ids": ["s1"],
                "matched_sentence_indexes": [0],
            }
        ],
        "total": 1,
        "next_offset": None,
    }

    await mcp.call_tool(
        "find_paragraphs",
        {"document_id": "d1", "criteria": {"type": "word", "word": "murder"}, "include_characters": True},
    )
    # the flag reached the search: the second call searched with it, and neither
    # call raised (validated parameters)
    assert [call["include_characters"] for call in search_repo.calls] == [False, True]
    _account_id.reset(token)


def _character_row(character_id: str, title: str, first_name: str) -> dict[str, object]:
    return {"id": character_id, "title": title, "first_name": first_name, "middle_names": [], "surname": "Karakas", "nicknames": []}


@pytest.mark.asyncio
async def test_a_name_that_fits_several_characters_is_an_error_that_lists_them_and_is_not_logged(repos, caplog) -> None:
    directory = [_character_row("k1", "Brother", "Kiral"), _character_row("k2", "Sister", "Mina")]
    mcp = _mount(repos, _StubSearchRepo(directory=directory))
    token = _account_id.set("acct-1")

    with caplog.at_level("DEBUG"):
        async with Client(mcp) as client:
            searched = await client.call_tool(
                "find_paragraphs", {"document_id": "d1", "criteria": {"type": "character", "character": "Karakas"}}
            )
            named = await client.call_tool("get_character", {"document_id": "d1", "character": "Karakas"})
    _account_id.reset(token)

    for result in (searched, named):
        assert result.is_error is True
        message = result.content[0].text
        for listed in ("k1", "Brother", "k2", "Sister"):
            assert listed in message
    for name in ("Brother", "Sister", "Karakas", "Kiral", "Mina"):
        assert name not in caplog.text


@pytest.mark.asyncio
async def test_find_paragraphs_refuses_an_unknown_character(repos) -> None:
    mcp = _mount(repos, _StubSearchRepo(rows=[_murder_row()]))
    token = _account_id.set("acct-1")

    with pytest.raises(ToolError, match="no such character"):
        await mcp.call_tool("find_paragraphs", {"document_id": "d1", "criteria": {"type": "character", "character": "Nobody"}})
    _account_id.reset(token)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("find_paragraphs", {"criteria": {"type": "word", "word": "murder"}}),
        ("find_character", {"character": "k1"}),
        ("get_character", {"character": "k1"}),
        ("list_chapters", {}),
    ],
)
async def test_another_accounts_document_is_refused_like_an_unknown_one(repos, tool: str, arguments: dict[str, Any]) -> None:
    directory = [_character_row("k1", "Brother", "Kiral")]
    messages = []
    for search_repo in (_StubSearchRepo([_murder_row()], directory=directory, owner="acct-1"), _StubSearchRepo(exists=False)):
        mcp = _mount(repos, search_repo)
        token = _account_id.set("acct-2")
        with pytest.raises(ToolError) as raised:
            await mcp.call_tool(tool, {"document_id": "d1", **arguments})
        _account_id.reset(token)
        messages.append(str(raised.value))

    assert messages[0] == messages[1]
    assert "no such document" in messages[0]


@pytest.mark.asyncio
async def test_every_tool_is_declared_read_only() -> None:
    mcp = MCPServer("DockB")
    mount_tools(mcp, _readers(MagicMock(), _StubSearchRepo()))

    for tool in await mcp.list_tools():
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True, tool.name


@pytest.mark.asyncio
async def test_find_paragraphs_answers_many_matches_in_capped_parts(repos) -> None:
    rows = [{**_murder_row(), "id": f"p{number}", "sentences": [{"id": "s", "text": "murder " + "x" * 1000}]} for number in range(100)]
    mcp = _mount(repos, _StubSearchRepo(rows=rows))
    token = _account_id.set("acct-1")

    read: list[str] = []
    offset: int | None = 0
    calls = 0
    while offset is not None:
        arguments: dict[str, Any] = {"document_id": "d1", "criteria": {"type": "word", "word": "murder"}}
        result = await mcp.call_tool("find_paragraphs", {**arguments, "offset": offset} if offset else arguments)
        answer = result.structured_content
        assert len(json.dumps(answer, ensure_ascii=False)) <= MAX_RESPONSE_CHARS
        assert answer["total"] == 100
        read.extend(item["paragraph"]["id"] for item in answer["items"])
        offset = answer["next_offset"]
        calls += 1
    _account_id.reset(token)

    assert read == [f"p{number}" for number in range(100)]
    assert calls > 1


@pytest.mark.asyncio
async def test_find_paragraphs_past_the_last_match_answers_nothing_more(repos) -> None:
    mcp = _mount(repos, _StubSearchRepo(rows=[_murder_row()]))
    token = _account_id.set("acct-1")

    result = await mcp.call_tool("find_paragraphs", {"document_id": "d1", "criteria": {"type": "word", "word": "murder"}, "offset": 5})
    with pytest.raises(ToolError, match="offset"):
        await mcp.call_tool("find_paragraphs", {"document_id": "d1", "criteria": {"type": "word", "word": "murder"}, "offset": -1})
    _account_id.reset(token)

    assert result.structured_content == {"items": [], "total": 1, "next_offset": None}
