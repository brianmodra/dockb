"""Integration test: the Word filter's chapter match against a live graph.

The match rebuilds each paragraph's text from its tokens in Cypher and runs a
Java regular expression over it, so only a live Neo4j shows what it finds.
"""

import pytest

from dockb.repositories.chapter_repository import ChapterRepository
from dockb.services.word_match import word_pattern

pytestmark = pytest.mark.integration

OWNER = "acct-test-word-match"
DOCUMENT_ID = "d-test-word-match"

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


def _add(session, chapter_id: str, paragraphs: list[list[list[list[str]]]], *, index: int, category: str = "Chapter") -> None:
    session.run(
        _CHAPTER_CYPHER,
        document_id=DOCUMENT_ID,
        owner=OWNER,
        chapter_id=f"{DOCUMENT_ID}-{chapter_id}",
        category=category,
        index=index,
        paragraphs=paragraphs,
    )


def _sentence(*words: str) -> list[list[str]]:
    """A sentence's tokens, each followed by one space, the last by none."""
    return [[word, " " if i < len(words) - 1 else ""] for i, word in enumerate(words)]


@pytest.fixture()
def repo(neo4j_session):
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)
    _add(neo4j_session, "plain", [[_sentence("The", "catalogue", "arrived", ".")]], index=0)
    _add(neo4j_session, "split", [[_sentence("We", "saw", "the"), _sentence("Cat", "ran")]], index=1)
    _add(neo4j_session, "inside", [[_sentence("Bathe", "cat", "now", ".")]], index=2)
    _add(neo4j_session, "apart", [[_sentence("Only", "the")], [_sentence("cat")]], index=3)
    _add(neo4j_session, "longer", [[_sentence("Then", "catalogues", "came")]], index=5)
    _add(neo4j_session, "apostrophe", [[[["O’Donnell", " "], ["did", ""], ["n’t", " "], ["come", ""], [".", ""]]]], index=6)
    _add(neo4j_session, "ellipsis", [[_sentence("She", "waited", "…", "then", "left", ".")]], index=7)
    _add(neo4j_session, "quoted", [[[["“", ""], ["Élan", ""], ["”", " "], ["she", " "], ["said", ""], [".", ""]]]], index=8)
    _add(neo4j_session, "person", [[_sentence("The", "cat", "lover", ".")]], index=4, category="Character")
    yield ChapterRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, document_id=DOCUMENT_ID)


def _ids(repo: ChapterRepository, words: str, owner: str = OWNER) -> list[str]:
    pattern = word_pattern(words)
    assert pattern is not None
    return [chapter_id.removeprefix(f"{DOCUMENT_ID}-") for chapter_id in repo.find_chapters_matching(DOCUMENT_ID, pattern, owner)]


def test_matches_words_that_start_with_the_typed_words_ignoring_case(repo) -> None:
    assert _ids(repo, "THE cat") == ["plain", "split", "longer"]


def test_a_typed_word_must_start_a_word(repo) -> None:
    assert _ids(repo, "bat") == ["inside"]
    assert not _ids(repo, "athe")
    assert "inside" not in _ids(repo, "the cat")


def test_a_phrase_does_not_run_from_one_paragraph_into_the_next(repo) -> None:
    assert "apart" not in _ids(repo, "the cat")


def test_character_chapters_are_not_searched(repo) -> None:
    assert "person" not in _ids(repo, "cat lover")


def test_another_owners_document_matches_nothing(repo) -> None:
    assert not _ids(repo, "cat", owner="someone-else")


def test_a_straight_apostrophe_finds_a_curly_one(repo) -> None:
    assert _ids(repo, "o'donnell didn't") == ["apostrophe"]


def test_three_full_stops_find_a_spaced_ellipsis_character(repo) -> None:
    assert _ids(repo, "waited...then") == ["ellipsis"]
    assert _ids(repo, "waited...") == ["ellipsis"]


def test_words_beginning_with_punctuation_are_found_inside_a_word(repo) -> None:
    assert _ids(repo, "’t come") == ["apostrophe"]


def test_case_is_ignored_for_accented_letters(repo) -> None:
    assert _ids(repo, "élan") == ["quoted"]


def test_a_straight_double_quote_finds_a_curly_one(repo) -> None:
    assert _ids(repo, '"élan" she') == ["quoted"]


def test_the_paragraphs_that_match_come_in_reading_order_with_their_chapters(repo) -> None:
    pattern = word_pattern("cat")
    assert pattern is not None

    rows = repo.find_paragraphs_matching(DOCUMENT_ID, pattern, OWNER)

    assert [(row["chapter_id"].removeprefix(f"{DOCUMENT_ID}-"), row["chapter_index"], row["index"]) for row in rows] == [
        ("plain", 0, 0),
        ("split", 1, 0),
        ("inside", 2, 0),
        ("apart", 3, 1),
        ("longer", 5, 0),
    ]
    assert rows[3]["id"] == f"{DOCUMENT_ID}-apart-p1"


def test_another_owners_paragraphs_do_not_match(repo) -> None:
    pattern = word_pattern("cat")
    assert pattern is not None
    assert not repo.find_paragraphs_matching(DOCUMENT_ID, pattern, "someone-else")
