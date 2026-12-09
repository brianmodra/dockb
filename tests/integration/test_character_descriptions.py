"""Integration test: each character's role and occupation lines, read from a live graph.

The paragraphs are picked by their first token and their text rebuilt from the
tokens in Cypher, so only a live Neo4j shows which paragraphs it finds.
"""

import pytest

from dockb.repositories.chapter_repository import ChapterRepository

pytestmark = pytest.mark.integration

OWNER = "acct-test-character-descriptions"
DOCUMENT_ID = "d-test-character-descriptions"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $document_id})
OPTIONAL MATCH (ch:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(ch)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE d, ch, p, s, t
"""

_CHAPTER_CYPHER = """
MERGE (d:Document {id: $document_id, owner: $owner})
CREATE (ch:Chapter {id: $chapter_id, category: $category})-[:PART_OF {index: $index}]->(d)
WITH ch
UNWIND range(0, size($paragraphs) - 1) AS pi
CREATE (p:Paragraph {id: $chapter_id + '-p' + toString(pi)})-[:PART_OF {index: pi}]->(ch)
WITH p, $paragraphs[pi] AS sentences
UNWIND range(0, size(sentences) - 1) AS si
CREATE (s:Sentence {id: p.id + '-s' + toString(si)})-[:PART_OF {index: si}]->(p)
WITH s, sentences[si] AS tokens
UNWIND range(0, size(tokens) - 1) AS ti
CREATE (:Token {text: tokens[ti][0], trailing_ws: tokens[ti][1]})-[:PART_OF {index: ti}]->(s)
"""


def _add(session, chapter_id: str, paragraphs: list[list[list[list[str]]]], *, index: int, category: str = "Character") -> None:
    session.run(
        _CHAPTER_CYPHER,
        document_id=DOCUMENT_ID,
        owner=OWNER,
        chapter_id=chapter_id,
        category=category,
        index=index,
        paragraphs=paragraphs,
    )


def _sentence(*tokens: str) -> list[list[str]]:
    """A sentence's tokens; a token ending in a space keeps it as its trailing whitespace."""
    return [[token.rstrip(" "), " " if token.endswith(" ") else ""] for token in tokens]


@pytest.fixture()
def repo(neo4j_session):
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)
    _add(
        neo4j_session,
        "cooper",
        [
            [_sentence("Physical ", "Description", ":", " ", "Tall", ".")],
            [_sentence("Role ", "in ", "Story", ": ", "Police ", "mate", ".")],
            [_sentence("Occupation", ": ", "Police ", "Sergeant", "."), _sentence("Retired", ".")],
        ],
        index=0,
    )
    _add(neo4j_session, "plot", [[_sentence("Role ", "in ", "Story", ": ", "none", ".")]], index=1, category="Chapter")
    yield ChapterRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)


def test_reads_the_role_and_occupation_paragraphs_of_character_chapters(repo) -> None:
    assert repo.character_descriptions(DOCUMENT_ID, OWNER) == {
        "cooper": {"role": "Police mate.", "occupation": "Police Sergeant. Retired."},
    }


def test_another_owners_document_has_no_descriptions(repo) -> None:
    assert not repo.character_descriptions(DOCUMENT_ID, "someone-else")
