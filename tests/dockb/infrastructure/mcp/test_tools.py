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
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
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


def _chapter_document() -> Document:
    document = Document(id="d1", state=DataState.SYNC)
    chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
    paragraph = Paragraph(id="p1", layout_kind="quoted", layout_variant="reading", state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    for word in ("The", "murder", "was", "discovered."):
        sentence.tokens.append(Token(text=word, trailing_ws=" ", state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    chapter.paragraphs.append(paragraph)
    document.chapters.append(chapter)
    return document


@pytest.fixture()
def repos():
    return_fixture = {"search": _StubSearchRepo()}
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = None
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.find_character_title.return_value = None
    chapter_repo.find_id_by_title.return_value = "c1"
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
    assert names == ["list_documents", "list_chapters", "get_chapter", "get_character_name", "find_paragraphs"]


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
    chapter_repo = repos[0]
    chapter_repo.load.return_value = _chapter_document().chapters[0]
    search_repo.rows = [_murder_row()]
    search_repo.directory = [
        {"id": "k1", "title": "Karakas", "first_name": "Kiral", "middle_names": [], "surname": "Karakas", "nicknames": []}
    ]
    mcp = _mount(repos, search_repo)
    token = _account_id.set("acct-1")

    with caplog.at_level("INFO", logger="dockb.infrastructure.mcp.tools"):
        await mcp.call_tool("get_chapter", {"chapter_id": "c1"})
        await mcp.call_tool("find_paragraphs", {"document_id": "d1", "criteria": {"type": "word", "word": "murder"}})
        await mcp.call_tool("get_character_name", {"document_id": "d1", "character": "Karakas"})

    messages = [record.getMessage() for record in caplog.records]
    assert any("get_chapter <-" in message and "c1" in message for message in messages)
    assert any("get_chapter -> 1 paragraph(s)" in message for message in messages)
    assert any("find_paragraphs <-" in message and "d1" in message for message in messages)
    assert any("find_paragraphs -> 1 paragraph(s)" in message for message in messages)
    assert any("get_character_name <-" in message and "d1" in message for message in messages)
    assert "murder" not in caplog.text
    assert any("get_character_name -> k1" in message for message in messages)
    assert "Karakas" not in caplog.text
    assert "Kiral" not in caplog.text
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_get_chapter_answers_for_the_tokens_account(repos) -> None:
    chapter_repo, _search = repos
    chapter_repo.load.return_value = _chapter_document().chapters[0]
    mcp = _mount(repos, _StubSearchRepo())
    token = _account_id.set("acct-1")

    chapter = await mcp.call_tool("get_chapter", {"chapter_id": "c1"})

    assert chapter is not None
    chapter_repo.load.assert_called_once_with("c1", "acct-1")
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_get_chapter_without_a_bound_account_is_refused(repos) -> None:
    mcp = _mount(repos, _StubSearchRepo())

    with pytest.raises(ToolError, match="account"):
        await mcp.call_tool("get_chapter", {"chapter_id": "c1"})


@pytest.mark.asyncio
async def test_get_chapter_resolves_a_title_within_a_document(repos) -> None:
    chapter_repo, _search = repos
    chapter_repo.load.return_value = _chapter_document().chapters[0]
    mcp = _mount(repos, _StubSearchRepo())
    token = _account_id.set("acct-1")

    chapter = await mcp.call_tool("get_chapter", {"document_id": "d1", "title": "Opening 1"})

    chapter_repo.find_id_by_title.assert_called_once_with("d1", "Opening 1", "acct-1")
    assert chapter is not None
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_get_chapter_slices_paragraphs_with_start_and_end_index(repos) -> None:
    chapter_repo, _search = repos
    doc = _chapter_document()
    chapter_model = doc.chapters[0]
    for par_id in ("p2", "p3"):
        par = Paragraph(id=par_id, state=DataState.SYNC)
        sent = Sentence(state=DataState.SYNC)
        sent.tokens.append(Token(text="Later.", trailing_ws=" ", state=DataState.SYNC))
        par.sentences.append(sent)
        chapter_model.paragraphs.append(par)
    chapter_repo.load.return_value = chapter_model
    mcp = _mount(repos, _StubSearchRepo())
    tools = {tool.name: tool for tool in await mcp.list_tools()}
    assert "start_index" in tools["get_chapter"].input_schema["properties"]
    assert "end_index" in tools["get_chapter"].input_schema["properties"]
    assert "start_index" in tools["get_chapter"].description

    token = _account_id.set("acct-1")
    result = await mcp.call_tool(
        "get_chapter",
        {"chapter_id": "c1", "start_index": 1, "end_index": 1},
    )
    _account_id.reset(token)

    assert result.is_error is False
    paragraphs = result.structured_content["paragraphs"]
    assert [(par["id"], par["index"]) for par in paragraphs] == [("p2", 1)]


@pytest.mark.asyncio
async def test_get_character_name_answers_the_name_parts(repos) -> None:
    _chapter, _search = repos
    search_repo = _StubSearchRepo(
        directory=[
            {
                "id": "k1",
                "title": "Karakas",
                "first_name": "Kiral",
                "middle_names": ["Ilyana"],
                "surname": "Karakas",
                "nicknames": ["Adams"],
            }
        ]
    )
    mcp = _mount(repos, search_repo)
    token = _account_id.set("acct-1")

    result = await mcp.call_tool("get_character_name", {"document_id": "d1", "character": "Karakas"})
    _account_id.reset(token)

    assert result.is_error is False
    assert result.structured_content == {
        "id": "k1",
        "title": "Karakas",
        "first_name": "Kiral",
        "middle_names": ["Ilyana"],
        "surname": "Karakas",
        "nicknames": ["Adams"],
    }


@pytest.mark.asyncio
async def test_get_character_name_refuses_an_unknown_character(repos) -> None:
    mcp = _mount(repos, _StubSearchRepo())
    token = _account_id.set("acct-1")

    with pytest.raises(ToolError, match="no such character"):
        await mcp.call_tool("get_character_name", {"document_id": "d1", "character": "Nobody"})
    _account_id.reset(token)


@pytest.mark.asyncio
async def test_get_character_name_without_a_bound_account_is_refused(repos) -> None:
    mcp = _mount(repos, _StubSearchRepo())

    with pytest.raises(ToolError, match="account"):
        await mcp.call_tool("get_character_name", {"document_id": "d1", "character": "k1"})


@pytest.mark.asyncio
async def test_find_paragraphs_answers_the_selection(repos) -> None:
    _chapter, search_repo = repos
    chapter_repo = repos[0]
    chapter_repo.load.return_value = _chapter_document().chapters[0]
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
            named = await client.call_tool("get_character_name", {"document_id": "d1", "character": "Karakas"})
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
        ("get_character_name", {"character": "k1"}),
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


def _long_chapter(paragraph_count: int) -> Chapter:
    chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
    for number in range(paragraph_count):
        paragraph = Paragraph(id=f"p{number}", state=DataState.SYNC)
        sentence = Sentence(state=DataState.SYNC)
        sentence.tokens.append(Token(text="x" * 1000, state=DataState.SYNC))
        paragraph.sentences.append(sentence)
        chapter.paragraphs.append(paragraph)
    return chapter


@pytest.mark.asyncio
async def test_get_chapter_answers_a_long_chapter_in_capped_parts(repos) -> None:
    chapter_repo, _search = repos
    chapter_repo.load.return_value = _long_chapter(100)
    mcp = _mount(repos, _StubSearchRepo())
    token = _account_id.set("acct-1")

    read: list[int] = []
    start: int | None = 0
    calls = 0
    while start is not None:
        result = await mcp.call_tool("get_chapter", {"chapter_id": "c1", "start_index": start} if start else {"chapter_id": "c1"})
        answer = result.structured_content
        assert len(json.dumps(answer, ensure_ascii=False)) <= MAX_RESPONSE_CHARS
        read.extend(paragraph["index"] for paragraph in answer["paragraphs"])
        start = answer["next_start_index"]
        calls += 1
    _account_id.reset(token)

    assert read == list(range(100))
    assert calls > 1


@pytest.mark.asyncio
async def test_get_chapter_stops_at_end_index_without_offering_more(repos) -> None:
    chapter_repo, _search = repos
    chapter_repo.load.return_value = _long_chapter(100)
    mcp = _mount(repos, _StubSearchRepo())
    token = _account_id.set("acct-1")

    result = await mcp.call_tool("get_chapter", {"chapter_id": "c1", "start_index": 3, "end_index": 4})
    _account_id.reset(token)

    assert [paragraph["index"] for paragraph in result.structured_content["paragraphs"]] == [3, 4]
    assert result.structured_content["next_start_index"] is None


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
