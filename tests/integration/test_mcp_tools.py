"""Integration test: every MCP manuscript tool, through the real repositories and services, against a live graph."""

from typing import Any
from unittest.mock import MagicMock

import pytest
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from dockb.infrastructure.mcp.auth import _account_id  # pylint: disable=protected-access
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.infrastructure.mcp.tools import mount_tools
from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.document_repository import DocumentRepository
from dockb.repositories.mentions_repository import MentionsRepository
from dockb.repositories.paragraph_search_repository import ParagraphSearchRepository
from dockb.repositories.passage_repository import PassageRepository
from dockb.repositories.sentence_repository import SentenceRepository
from dockb.services.crud_services import ChapterService, DocumentService
from dockb.services.passage_search import PassageSearch

pytestmark = pytest.mark.integration

OWNER = "acct-test-mcp-tools"
DOCUMENT_ID = "d-test-mcp-tools"
CHAPTER_ID = f"{DOCUMENT_ID}-one"
MARY_ID = f"{DOCUMENT_ID}-mary"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $document_id})
OPTIONAL MATCH (ch:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(ch)
OPTIONAL MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p)
OPTIONAL MATCH (x:Passage)-[:PART_OF]->(ch)
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE d, ch, p, e, x, u, s, t
"""

# The chapter reads: “Where?” Mary asked.
_CREATE_CYPHER = """
CREATE (d:Document {id: $document_id, owner: $owner, title: 'The Long Road', author: 'A. Writer'})
CREATE (mary:Chapter {id: $mary_id, title: 'Mary', category: 'Character', first_name: 'Mary', surname: 'Holt', age: 41})
CREATE (mary)-[:PART_OF {index: 1}]->(d)
CREATE (ch:Chapter {id: $chapter_id, title: 'Opening 1', category: 'Chapter', pov: $mary_id})-[:PART_OF {index: 0}]->(d)
CREATE (p:Paragraph {id: $document_id + '-p', mentions_checked_at: '2026-01-01T00:00:00Z'})-[:PART_OF {index: 0}]->(ch)
CREATE (:ParagraphEmbedding {id: $document_id + '-e', embedding: [1.0, 0.0]})-[:PART_OF]->(p)
CREATE (s:Sentence {id: $document_id + '-s'})-[:PART_OF {index: 0}]->(p)
CREATE (:Token {id: $document_id + '-t0', text: '“', trailing_ws: '', type: 'punctuation'})-[:PART_OF {index: 0}]->(s)
CREATE (:Token {id: $document_id + '-t1', text: 'Where', trailing_ws: '', type: 'word'})-[:PART_OF {index: 1}]->(s)
CREATE (:Token {id: $document_id + '-t2', text: '?”', trailing_ws: ' ', type: 'punctuation'})-[:PART_OF {index: 2}]->(s)
CREATE (name:Token {id: $document_id + '-t3', text: 'Mary', trailing_ws: ' ', type: 'word'})-[:PART_OF {index: 3}]->(s)
CREATE (:Token {id: $document_id + '-t4', text: 'asked.', trailing_ws: '', type: 'word'})-[:PART_OF {index: 4}]->(s)
CREATE (name)-[:NAMES]->(mary)
CREATE (p)-[:MENTIONS {method: 'name', confidence: 1.0}]->(mary)
CREATE (u:Utterance {id: $document_id + '-u', ordinal: 1, text: 'Where?', text_hash: 'a'})-[:PART_OF]->(p)
CREATE (u)-[:SPANS {start_token: 0, end_token: 2}]->(s)
CREATE (u)-[:SPOKEN_BY {method: 'name', confidence: 1.0}]->(mary)
CREATE (later:Chapter {id: $document_id + '-two', title: 'Opening 2', category: 'Chapter'})-[:PART_OF {index: 2}]->(d)
CREATE (blank:Paragraph {id: $document_id + '-p2'})-[:PART_OF {index: 0}]->(later)
CREATE (here:Passage {id: $document_id + '-x1', stale: false, embedding: [1.0, 0.5]})-[:PART_OF]->(ch)
CREATE (there:Passage {id: $document_id + '-x2', stale: false, embedding: [0.0, 1.0]})-[:PART_OF]->(later)
CREATE (here)-[:COVERS]->(p)
CREATE (there)-[:COVERS]->(blank)
WITH s
MATCH (t:Token)-[:PART_OF]->(s)
SET t.lemma = toLower(t.text), t.pos = 'X'
"""

_CHAPTER = {"id": CHAPTER_ID, "title": "Opening 1", "index": 0}
_PARAGRAPH = {"id": f"{DOCUMENT_ID}-p", "index": 0}
_MARY = {"id": MARY_ID, "title": "Mary"}
_QUOTE = {
    "chapter": _CHAPTER,
    "paragraph": _PARAGRAPH,
    "quote": {"id": f"{DOCUMENT_ID}-u", "text": "Where?"},
    "speaker": _MARY,
    "confidence": 1.0,
    "method": "name",
}
_MARKDOWN = (
    f"---\nid: {CHAPTER_ID}\ntitle: Opening 1\ncategory: Chapter\npov: Mary\n---\n\n"
    f'<span data-par-id="{DOCUMENT_ID}-p" data-mentions="Mary">\n'
    f'<span speaker="Mary" utterance="{DOCUMENT_ID}-u">“Where?”</span> <span character="Mary">Mary</span> asked.\n'
    "</span>\n"
)

_CALLS: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
    ("list_chapters", {}, {"chapter": _CHAPTER, "pov": _MARY, "word_count": 3, "speakers": [_MARY]}),
    ("get_chapter", {"chapter_id": CHAPTER_ID}, {"chapter": _CHAPTER, "markdown": _MARKDOWN}),
    ("find_text", {"text": "mary ask"}, {"chapter": _CHAPTER, "paragraphs": [_PARAGRAPH]}),
    ("find_character", {"character": "holt"}, {"character": _MARY}),
    ("get_character", {"character": "Mary Holt"}, {"character": _MARY, "age": 41, "role": ""}),
    (
        "find_paragraphs",
        {"criteria": {"type": "character", "character": "Mary"}},
        {"chapter": _CHAPTER, "paragraph": _PARAGRAPH, "mentions": [_MARY]},
    ),
    (
        "find_passages",
        {"description": "Mary looks for a place"},
        {"chapter": _CHAPTER, "paragraphs": [{**_PARAGRAPH, "text": "“Where?” Mary asked."}]},
    ),
    (
        "find_related_passages",
        {"chapter_id": CHAPTER_ID, "paragraph_id": f"{DOCUMENT_ID}-p"},
        {
            "chapter": {"id": f"{DOCUMENT_ID}-two", "title": "Opening 2", "index": 2},
            "paragraphs": [{"id": f"{DOCUMENT_ID}-p2", "index": 0, "text": ""}],
        },
    ),
    ("list_mentions", {"chapter_id": CHAPTER_ID}, {"paragraph": _PARAGRAPH, "mentions": [_MARY], "checked": True}),
    ("list_quotes", {"chapter_id": CHAPTER_ID}, _QUOTE),
    ("find_quotes", {"character": "Mary", "text": "where"}, _QUOTE),
]


@pytest.fixture()
def mcp(neo4j_session):
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)
    neo4j_session.run(_CREATE_CYPHER, document_id=DOCUMENT_ID, owner=OWNER, chapter_id=CHAPTER_ID, mary_id=MARY_ID)
    chapters, sentences = ChapterRepository(neo4j_session), SentenceRepository(neo4j_session)
    mentions = MentionsRepository(neo4j_session)
    server = MCPServer("DockB")
    mount_tools(
        server,
        ManuscriptReaders(
            chapter_repo=chapters,
            search_repo=ParagraphSearchRepository(neo4j_session),
            documents=DocumentService(MagicMock(), DocumentRepository(neo4j_session)),
            chapters=ChapterService(MagicMock(), chapters, mentions_repo=mentions, mentions_sentence_repo=sentences),
            utterances=sentences,
            mentions=mentions,
            passages=PassageSearch(PassageRepository(neo4j_session), embed=lambda texts, _: [[1.0, 0.5] for _ in texts]),
        ),
    )
    yield server
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)


async def _call(mcp: MCPServer, account: str, tool: str, arguments: dict[str, Any]) -> Any:
    token = _account_id.set(account)
    try:
        return (await mcp.call_tool(tool, arguments)).structured_content
    finally:
        _account_id.reset(token)


@pytest.mark.asyncio
async def test_list_documents_answers_only_the_accounts_documents(mcp) -> None:
    [item] = (await _call(mcp, OWNER, "list_documents", {}))["items"]

    assert item["document"] == {"id": DOCUMENT_ID, "title": "The Long Road"}
    assert (item["settings"]["author"], item["word_count"]) == ("A. Writer", 3)
    assert (await _call(mcp, "acct-other", "list_documents", {}))["items"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("tool", "arguments", "expected"), _CALLS, ids=[call[0] for call in _CALLS])
async def test_a_tool_answers_the_owner_and_refuses_another_account(mcp, tool, arguments, expected) -> None:
    arguments = {"document_id": DOCUMENT_ID, **arguments}

    item = (await _call(mcp, OWNER, tool, arguments))["items"][0]
    assert {name: item[name] for name in expected} == expected

    with pytest.raises(ToolError, match="no such document"):
        await _call(mcp, "acct-other", tool, arguments)


@pytest.mark.asyncio
async def test_every_tool_is_covered_here(mcp) -> None:
    assert {tool.name for tool in await mcp.list_tools()} == {"list_documents", *(call[0] for call in _CALLS)}
