"""Integration test: reading a document's kind of dialogue quotes, and outdating its dialogue, in a live graph."""

import pytest

from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.sentence_repository import SentenceRepository

pytestmark = pytest.mark.integration

_OWNER = "acct-test-quotes"
_OTHER_OWNER = "acct-test-quotes-other"

_CLEANUP_CYPHER = "MATCH (n) WHERE n.id STARTS WITH 'test-quotes-' DETACH DELETE n"

_SETUP_CYPHER = """
UNWIND $documents AS row
CREATE (d:Document {id: 'test-quotes-' + row.name, owner: $owner, dialogue_quotes: row.quotes})
CREATE (c:Chapter {id: d.id + '-c'})-[:PART_OF {index: 0}]->(d)
CREATE (p:Paragraph {id: d.id + '-p'})-[:PART_OF {index: 0}]->(c)
CREATE (:Sentence {id: d.id + '-s', dialogue_checked_at: 'earlier'})-[:PART_OF {index: 0}]->(p)
"""

_CHECKED_CYPHER = """
MATCH (s:Sentence) WHERE s.id STARTS WITH 'test-quotes-' AND s.dialogue_checked_at IS NOT NULL
RETURN s.id AS id ORDER BY id
"""


@pytest.fixture(name="session")
def fixture_session(neo4j_session):
    neo4j_session.run(_CLEANUP_CYPHER).consume()
    documents = [{"name": "single", "quotes": "single"}, {"name": "unset", "quotes": None}]
    neo4j_session.run(_SETUP_CYPHER, documents=documents, owner=_OWNER).consume()
    yield neo4j_session
    neo4j_session.run(_CLEANUP_CYPHER).consume()


def _checked(session) -> list[str]:
    return [record["id"] for record in session.run(_CHECKED_CYPHER)]


def test_a_chapter_answers_its_documents_kind_of_quotes(session) -> None:
    repo = ChapterRepository(session)

    assert repo.find_dialogue_quotes("test-quotes-single-c", _OWNER) == "single"
    assert repo.find_dialogue_quotes("test-quotes-unset-c", _OWNER) == "double"
    assert repo.find_dialogue_quotes("test-quotes-single-c", _OTHER_OWNER) == "double"


def test_only_the_owners_document_has_its_dialogue_outdated(session) -> None:
    repo = SentenceRepository(session)

    repo.outdate_document_dialogue("test-quotes-single", owner=_OTHER_OWNER)
    assert _checked(session) == ["test-quotes-single-s", "test-quotes-unset-s"]

    repo.outdate_document_dialogue("test-quotes-single", owner=_OWNER)
    assert _checked(session) == ["test-quotes-unset-s"]
