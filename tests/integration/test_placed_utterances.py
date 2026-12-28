"""Integration test: a document's quotes with their places, against a live graph."""

import pytest

from dockb.repositories.sentence_repository import SentenceRepository
from dockb.services.word_match import word_pattern

pytestmark = pytest.mark.integration

OWNER = "acct-test-placed-utterances"
DOCUMENT_ID = "d-test-placed-utterances"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $document_id})
OPTIONAL MATCH (ch:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(ch)
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
DETACH DELETE d, ch, p, u
"""

# The first chapter's id sorts after the second's, so an order by id would show.
_CREATE_CYPHER = """
CREATE (d:Document {id: $document_id, owner: $owner})
CREATE (mary:Chapter {id: $document_id + '-mary', title: 'Mary', category: 'Character'})-[:PART_OF {index: 2}]->(d)
CREATE (first:Chapter {id: $document_id + '-z', title: 'Opening 1'})-[:PART_OF {index: 0}]->(d)
CREATE (second:Chapter {id: $document_id + '-a', title: 'Opening 2'})-[:PART_OF {index: 1}]->(d)
CREATE (p:Paragraph {id: $document_id + '-p'})-[:PART_OF {index: 4}]->(first)
CREATE (q:Paragraph {id: $document_id + '-q'})-[:PART_OF {index: 0}]->(second)
CREATE (:Utterance {id: 'u-2', ordinal: 2, text: 'It’s late.', text_hash: 'b'})-[:PART_OF]->(p)
CREATE (one:Utterance {id: 'u-1', ordinal: 1, text: 'Where were you?', text_hash: 'a'})-[:PART_OF]->(p)
CREATE (:Utterance {id: 'u-3', ordinal: 1, text: 'Nowhere.', text_hash: 'c'})-[:PART_OF]->(q)
CREATE (one)-[:SPOKEN_BY {method: 'name', confidence: 1.0}]->(mary)
"""


@pytest.fixture()
def repo(neo4j_session):
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)
    neo4j_session.run(_CREATE_CYPHER, document_id=DOCUMENT_ID, owner=OWNER)
    yield SentenceRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)


def test_quotes_come_in_reading_order_with_their_places_and_verdicts(repo) -> None:
    quotes = repo.list_placed_utterances(DOCUMENT_ID, owner=OWNER)

    assert [(quote.record.id, quote.chapter_title, quote.chapter_index, quote.paragraph_index) for quote in quotes] == [
        ("u-1", "Opening 1", 0, 4),
        ("u-2", "Opening 1", 0, 4),
        ("u-3", "Opening 2", 1, 0),
    ]
    assert [(edge.title, edge.method) for edge in quotes[0].record.edges] == [("Mary", "name")]
    assert quotes[1].record.edges == ()


def test_a_chapter_narrows_the_quotes(repo) -> None:
    quotes = repo.list_placed_utterances(DOCUMENT_ID, owner=OWNER, chapter_id=f"{DOCUMENT_ID}-a")

    assert [quote.record.id for quote in quotes] == ["u-3"]


@pytest.mark.parametrize(("words", "expected"), [("it's", ["u-2"]), ("WHERE", ["u-1"]), ("where nowhere", [])])
def test_text_must_be_in_the_quote_by_the_word_filters_rule(repo, words: str, expected: list[str]) -> None:
    quotes = repo.list_placed_utterances(DOCUMENT_ID, owner=OWNER, pattern=word_pattern(words))

    assert [quote.record.id for quote in quotes] == expected


def test_another_account_reads_no_quotes(repo) -> None:
    assert not repo.list_placed_utterances(DOCUMENT_ID, owner="acct-other")
