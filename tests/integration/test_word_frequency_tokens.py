"""Integration test: the word frequency report's read of a document, against a live graph."""

import pytest

from dockb.repositories.chapter_repository import ChapterRepository, SentenceTokens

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
CREATE (s:Sentence)-[:PART_OF {index: 0}]->(:Paragraph {id: $document_id + '-first'})-[:PART_OF {index: 0}]->(ch)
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
    assert repo.list_sentence_tokens(DOCUMENT_ID, OWNER) == [
        SentenceTokens(
            f"{DOCUMENT_ID}-one", f"{DOCUMENT_ID}-first", [["Nora", " ", "PROPN", f"{DOCUMENT_ID}-nora"], ["ran", "", "VERB", None]]
        )
    ]


def test_reads_the_sentences_in_reading_order(repo, neo4j_session) -> None:
    neo4j_session.run("CREATE (:Document {id: $document_id, owner: $owner})", document_id=DOCUMENT_ID, owner=OWNER)
    places = [(chapter, paragraph, sentence) for chapter in (1, 0) for paragraph in (1, 0) for sentence in (1, 0)]
    neo4j_session.run(
        """
        MATCH (d:Document {id: $document_id})
        UNWIND $places AS place
        MERGE (c:Chapter {id: $document_id + '-c' + place[0]})
        MERGE (c)-[:PART_OF {index: place[0]}]->(d)
        MERGE (p:Paragraph {id: c.id + '-p' + place[1]})
        MERGE (p)-[:PART_OF {index: place[1]}]->(c)
        CREATE (s:Sentence)-[:PART_OF {index: place[2]}]->(p)
        CREATE (:Token {text: toString(place[0]) + place[1] + place[2]})-[:PART_OF {index: 0}]->(s)
        """,
        document_id=DOCUMENT_ID,
        places=[list(place) for place in places],
    )

    sentences = repo.list_sentence_tokens(DOCUMENT_ID, OWNER)

    assert [sentence.tokens[0][0] for sentence in sentences] == ["000", "001", "010", "011", "100", "101", "110", "111"]
    assert sentences[2][:2] == (f"{DOCUMENT_ID}-c0", f"{DOCUMENT_ID}-c0-p1")


def test_an_empty_document_has_no_sentences(repo, neo4j_session) -> None:
    neo4j_session.run("CREATE (:Document {id: $document_id, owner: $owner})", document_id=DOCUMENT_ID, owner=OWNER)
    assert repo.list_sentence_tokens(DOCUMENT_ID, OWNER) == []


def test_another_owners_document_is_absent(repo, neo4j_session) -> None:
    neo4j_session.run(_CREATE_CYPHER, document_id=DOCUMENT_ID, owner=OWNER)
    assert repo.list_sentence_tokens(DOCUMENT_ID, "someone-else") is None
