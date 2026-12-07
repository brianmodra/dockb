"""Integration test: the word frequency report's read of a document, against a live graph."""

import pytest

from dockb.repositories.chapter_repository import ChapterRepository

pytestmark = pytest.mark.integration

OWNER = "acct-test-word-frequency"
DOCUMENT_ID = "d-test-word-frequency"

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
CREATE (person:Chapter {id: $document_id + '-nora', category: 'Character'})-[:PART_OF {index: 1}]->(d)
CREATE (:Token {text: 'Sheet'})-[:PART_OF {index: 0}]->(:Sentence)-[:PART_OF {index: 0}]->(:Paragraph)-[:PART_OF {index: 0}]->(person)
CREATE (ch:Chapter {id: $document_id + '-one'})-[:PART_OF {index: 0}]->(d)
CREATE (s:Sentence)-[:PART_OF {index: 0}]->(:Paragraph)-[:PART_OF {index: 0}]->(ch)
CREATE (:Token {text: 'ran', trailing_ws: '', pos: 'VERB'})-[:PART_OF {index: 1}]->(s)
CREATE (nora:Token {text: 'Nora', trailing_ws: ' ', pos: 'PROPN'})-[:PART_OF {index: 0}]->(s)
CREATE (nora)-[:NAMES]->(person)
"""


@pytest.fixture()
def repo(neo4j_session):
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)
    yield ChapterRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)


def test_reads_the_manuscripts_tokens_in_order_with_their_name_links(repo, neo4j_session) -> None:
    neo4j_session.run(_CREATE_CYPHER, document_id=DOCUMENT_ID, owner=OWNER)
    assert repo.list_sentence_tokens(DOCUMENT_ID, OWNER) == [[["Nora", " ", "PROPN", f"{DOCUMENT_ID}-nora"], ["ran", "", "VERB", None]]]


def test_an_empty_document_has_no_sentences(repo, neo4j_session) -> None:
    neo4j_session.run("CREATE (:Document {id: $document_id, owner: $owner})", document_id=DOCUMENT_ID, owner=OWNER)
    assert repo.list_sentence_tokens(DOCUMENT_ID, OWNER) == []


def test_another_owners_document_is_absent(repo, neo4j_session) -> None:
    neo4j_session.run(_CREATE_CYPHER, document_id=DOCUMENT_ID, owner=OWNER)
    assert repo.list_sentence_tokens(DOCUMENT_ID, "someone-else") is None
