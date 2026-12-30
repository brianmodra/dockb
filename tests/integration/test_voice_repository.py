"""Integration test: voice scores on a live graph, and that they go with the words they describe."""

from datetime import datetime, timezone

import pytest

from dockb.repositories.sentence_repository import SentenceRepository
from dockb.repositories.voice_repository import VoiceRepository

pytestmark = pytest.mark.integration

OWNER = "acct-test-voice-repository"
STRANGER = "acct-test-voice-repository-stranger"
DOCUMENT_ID = "d-test-voice-repository"
CHAPTER_ID = "c-test-voice-repository"
PARAGRAPH_ID = "p-test-voice-repository"
MARY = "k-test-voice-repository-mary"
SCORES = tuple(range(6)) + (0,) * 7
WHEN = datetime(2026, 12, 31, 9, 30, tzinfo=timezone.utc)

_CLEANUP_CYPHER = """
MATCH (n) WHERE n.id IN [$document_id, $chapter_id, $paragraph_id, $mary] OR (n:Utterance AND n.paragraph_id = $paragraph_id)
DETACH DELETE n
"""

_SETUP_CYPHER = """
CREATE (d:Document {id: $document_id, owner: $owner})
CREATE (:Chapter {id: $mary, category: 'Character', title: 'Mary'})-[:PART_OF {index: 1}]->(d)
CREATE (ch:Chapter {id: $chapter_id, category: 'Chapter'})-[:PART_OF {index: 0}]->(d)
CREATE (:Paragraph {id: $paragraph_id})-[:PART_OF {index: 0}]->(ch)
"""

_PARAMS = {"document_id": DOCUMENT_ID, "chapter_id": CHAPTER_ID, "paragraph_id": PARAGRAPH_ID, "owner": OWNER, "mary": MARY}


def _row(utterance_id: str) -> dict[str, object]:
    return {
        "id": utterance_id,
        "paragraph_id": PARAGRAPH_ID,
        "ordinal": 1,
        "text": "Come here at once",
        "text_hash": "abcd",
        "checked_at": "2026-12-31T00:00:00+00:00",
        "spans": [],
        "speaker": {"character_id": MARY, "method": "name", "confidence": 1.0, "reference": "x"},
        "manual": None,
    }


@pytest.fixture(name="repo")
def _repo(neo4j_session):
    """A voice repository over a paragraph with two lines, cleaned up either side."""
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)
    neo4j_session.run(_SETUP_CYPHER, _PARAMS)
    SentenceRepository(neo4j_session).write_utterances(CHAPTER_ID, [_row("u-voice-1"), _row("u-voice-2")], owner=OWNER)
    yield VoiceRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)


def _scores(repo: VoiceRepository, owner: str = OWNER, scored_with: str = "m1") -> dict[str, tuple[int, ...]]:
    return repo.scores(DOCUMENT_ID, owner=owner, scored_with=scored_with)


def test_scores_are_read_back_in_order(repo):
    assert repo.store_scores(DOCUMENT_ID, {"u-voice-1": SCORES}, owner=OWNER, scored_with="m1") == 1

    assert _scores(repo) == {"u-voice-1": SCORES}


def test_scores_given_by_another_model_or_prompt_count_as_missing(repo):
    repo.store_scores(DOCUMENT_ID, {"u-voice-1": SCORES}, owner=OWNER, scored_with="m1")

    assert not _scores(repo, scored_with="m2")


def test_scoring_again_replaces_the_scores(repo):
    repo.store_scores(DOCUMENT_ID, {"u-voice-1": SCORES}, owner=OWNER, scored_with="m1")
    repo.store_scores(DOCUMENT_ID, {"u-voice-1": (5,) * 13}, owner=OWNER, scored_with="m2")

    assert not _scores(repo)
    assert _scores(repo, scored_with="m2") == {"u-voice-1": (5,) * 13}


def test_an_unchanged_line_keeps_its_scores_and_an_edited_one_loses_them(repo, neo4j_session):
    repo.store_scores(DOCUMENT_ID, {"u-voice-1": SCORES, "u-voice-2": SCORES}, owner=OWNER, scored_with="m1")

    SentenceRepository(neo4j_session).write_utterances(CHAPTER_ID, [_row("u-voice-1"), _row("u-voice-edited")], owner=OWNER)

    assert _scores(repo) == {"u-voice-1": SCORES}


def test_scores_for_a_line_that_is_gone_are_dropped(repo):
    assert repo.store_scores(DOCUMENT_ID, {"u-voice-1": SCORES, "u-voice-gone": SCORES}, owner=OWNER, scored_with="m1") == 1

    assert set(_scores(repo)) == {"u-voice-1"}


def test_another_account_neither_reads_nor_writes_scores(repo):
    assert repo.store_scores(DOCUMENT_ID, {"u-voice-1": SCORES}, owner=STRANGER, scored_with="m1") == 0
    assert not _scores(repo)

    repo.store_scores(DOCUMENT_ID, {"u-voice-1": SCORES}, owner=OWNER, scored_with="m1")
    assert not _scores(repo, owner=STRANGER)


def test_when_a_character_was_analysed_is_read_back(repo):
    assert not repo.analysed_at(DOCUMENT_ID, owner=OWNER)

    repo.mark_analysed(DOCUMENT_ID, [MARY], owner=OWNER, analysed_at=WHEN)

    assert repo.analysed_at(DOCUMENT_ID, owner=OWNER) == {MARY: WHEN}


def test_only_characters_can_be_marked_as_analysed(repo):
    repo.mark_analysed(DOCUMENT_ID, [CHAPTER_ID], owner=OWNER, analysed_at=WHEN)

    assert not repo.analysed_at(DOCUMENT_ID, owner=OWNER)


def test_another_account_neither_reads_nor_writes_when_a_character_was_analysed(repo):
    repo.mark_analysed(DOCUMENT_ID, [MARY], owner=STRANGER, analysed_at=WHEN)
    assert not repo.analysed_at(DOCUMENT_ID, owner=OWNER)

    repo.mark_analysed(DOCUMENT_ID, [MARY], owner=OWNER, analysed_at=WHEN)
    assert not repo.analysed_at(DOCUMENT_ID, owner=STRANGER)
