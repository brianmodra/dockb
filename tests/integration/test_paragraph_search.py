"""Integration test: the MCP paragraph search against a live graph."""

import pytest

from dockb.repositories.paragraph_search_repository import ParagraphSearchRepository

pytestmark = pytest.mark.integration

OWNER = "acct-test-paragraph-search"
DOCUMENT_ID = "d-test-paragraph-search"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $document_id})
OPTIONAL MATCH (ch:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(ch)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE d, ch, p, s, t
"""

_CREATE_CYPHER = """
CREATE (d:Document {id: $document_id, owner: $owner})
CREATE (nora:Chapter {id: $document_id + '-nora', title: 'Nora', category: 'Character'})-[:PART_OF {index: 1}]->(d)
CREATE (omar:Chapter {id: $document_id + '-omar', title: 'Omar', category: 'Character'})-[:PART_OF {index: 2}]->(d)
CREATE (ch:Chapter {id: $document_id + '-one', title: 'Opening 1'})-[:PART_OF {index: 0}]->(d)
CREATE (first:Paragraph {id: $document_id + '-p0'})-[:PART_OF {index: 0}]->(ch)
CREATE (second:Paragraph {id: $document_id + '-p1'})-[:PART_OF {index: 1}]->(ch)
CREATE (:Token {text: 'Ran', trailing_ws: ''})-[:PART_OF {index: 0}]->(:Sentence {id: 's0'})-[:PART_OF {index: 0}]->(first)
CREATE (:Token {text: 'Sat', trailing_ws: ''})-[:PART_OF {index: 0}]->(:Sentence {id: 's1'})-[:PART_OF {index: 0}]->(second)
CREATE (first)-[:MENTIONS]->(nora)
CREATE (first)-[:MENTIONS {stale: true}]->(omar)
"""


@pytest.fixture()
def repo(neo4j_session):
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)
    neo4j_session.run(_CREATE_CYPHER, document_id=DOCUMENT_ID, owner=OWNER)
    yield ParagraphSearchRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)


def test_a_match_carries_the_id_and_title_of_each_character_it_mentions(repo) -> None:
    rows = repo.match_paragraphs(DOCUMENT_ID, OWNER, compiled=("true", {}), include_characters=False)

    assert [(row["index"], row["mentions"]) for row in rows] == [(0, [{"id": f"{DOCUMENT_ID}-nora", "title": "Nora"}]), (1, [])]


def test_another_account_finds_nothing(repo) -> None:
    assert repo.match_paragraphs(DOCUMENT_ID, "acct-other", compiled=("true", {}), include_characters=False) == []
