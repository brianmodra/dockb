"""Integration test: the editor's chapter list rows against a live graph.

The word count and the mentions are computed inside one Cypher statement, so a
mocked session cannot show that they count the right tokens and follow the right
edges. This test builds a small document in the real graph and lists it.
"""

import pytest

from dockb.repositories.chapter_repository import ChapterRepository

pytestmark = pytest.mark.integration

OWNER = "acct-test-chapter-list"
OTHER_OWNER = "acct-test-chapter-list-other"
DOCUMENT_ID = "d-test-chapter-list"
CHAPTER_ID = "c-test-chapter-list"
CHARACTER_ID = "k-test-chapter-list"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $document_id})
OPTIONAL MATCH (ch:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(ch)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE d, ch, p, s, t
"""

# The sentence reads: “Hello O’Donnell, don’t Jael’s 42 —
_SETUP_CYPHER = """
CREATE (d:Document {id: $document_id, owner: $owner})
CREATE (k:Chapter {id: $character_id, title: 'Jael', category: 'Character', first_name: 'Jael', surname: 'Adams', nicknames: ['Jay']})
       -[:PART_OF {index: 1}]->(d)
CREATE (ch:Chapter {id: $chapter_id, title: 'Opening 1', act: 'Act I', category: 'Chapter', pov: $character_id})
       -[:PART_OF {index: 0}]->(d)
CREATE (ch)-[:MENTIONS {method: 'rollup', confidence: 1.0}]->(k)
CREATE (kp:Paragraph {id: $character_id + '-p'})-[:PART_OF {index: 0}]->(k)
CREATE (ks:Sentence {id: $character_id + '-s'})-[:PART_OF {index: 0}]->(kp)
CREATE (:Token {id: $character_id + '-t0', text: 'Brave', type: 'word'})-[:PART_OF {index: 0}]->(ks)
CREATE (:Token {id: $character_id + '-t1', text: '.', type: 'punctuation'})-[:PART_OF {index: 1}]->(ks)
CREATE (p:Paragraph {id: $chapter_id + '-p'})-[:PART_OF {index: 0}]->(ch)
CREATE (s:Sentence {id: $chapter_id + '-s'})-[:PART_OF {index: 0}]->(p)
WITH s
UNWIND range(0, size($tokens) - 1) AS i
CREATE (:Token {id: $chapter_id + '-t' + toString(i), text: $tokens[i][0], type: $tokens[i][1]})-[:PART_OF {index: i}]->(s)
"""

_TOKENS = [
    ["“", "extended"],
    ["Hello", "word"],
    ["O’Donnell", ""],
    [",", "punctuation"],
    ["do", "word"],
    ["n’t", ""],
    ["Jael", "word"],
    ["’s", ""],
    ["42", "number"],
    ["—", "extended"],
]

_PARAMS = {"document_id": DOCUMENT_ID, "chapter_id": CHAPTER_ID, "character_id": CHARACTER_ID, "owner": OWNER}


@pytest.fixture()
def repo(neo4j_session):
    """A repository over a fresh one-chapter, one-character document, cleaned up either side."""
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)
    neo4j_session.run(_SETUP_CYPHER, {**_PARAMS, "tokens": _TOKENS})
    yield ChapterRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)


def test_rows_carry_word_count_pov_mentions_and_character_names(repo):
    rows = repo.list_for_display(DOCUMENT_ID, OWNER)

    assert rows == [
        {
            "id": CHAPTER_ID,
            "title": "Opening 1",
            "act": "Act I",
            "category": "Chapter",
            "index": 0,
            "pov": "Jael",
            "pov_id": CHARACTER_ID,
            # Hello, O’Donnell, do, Jael, 42: contraction pieces and punctuation are not words.
            "word_count": 5,
            "mentions": [CHARACTER_ID],
            "first_name": "",
            "surname": "",
            "nicknames": [],
        },
        {
            "id": CHARACTER_ID,
            "title": "Jael",
            "act": "",
            "category": "Character",
            "index": 1,
            "pov": "",
            "pov_id": "",
            "word_count": 1,
            "mentions": [],
            "first_name": "Jael",
            "surname": "Adams",
            "nicknames": ["Jay"],
        },
    ]


def test_another_account_lists_nothing(repo):
    assert repo.list_for_display(DOCUMENT_ID, OTHER_OWNER) == []
