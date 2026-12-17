"""Integration test: the mentions repository's stamping against a live graph.

The stamp is one Cypher statement whose row semantics matter: an empty verdict
list is the "mentions nobody" verdict and must still write the
``mentions_checked_at`` stamp (state 2). A mocked session only records the
parameters, so this test creates a document, chapter and paragraph in the real
graph and reads the states back through the repository.
"""

import pytest

from dockb.repositories.mentions_repository import MentionsRepository

pytestmark = pytest.mark.integration

OWNER = "acct-test-mentions-repository"
DOCUMENT_ID = "d-test-mentions-repository"
CHAPTER_ID = "c-test-mentions-repository"
PARAGRAPH_ID = "p-test-mentions-repository"
CHARACTER_ID = "k-test-mentions-repository"

_CHECKED_AT = "2026-11-05T00:00:00Z"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (ch:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(ch)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE d, ch, p, s, t
"""

_SETUP_DOCUMENT_CYPHER = """
MERGE (d:Document {id: $document_id, owner: $owner})
MERGE (ch:Chapter {id: $chapter_id, category: 'Chapter'})
MERGE (p:Paragraph {id: $paragraph_id})
MERGE (ch)-[:PART_OF {index: 0}]->(d)
MERGE (p)-[:PART_OF {index: 0}]->(ch)
"""

_SETUP_CHARACTER_CYPHER = """
MERGE (d:Document {id: $document_id, owner: $owner})
MERGE (k:Chapter {id: $character_id, category: 'Character'})
MERGE (k)-[:PART_OF {index: 0}]->(d)
"""

_PARAMS = {"document_id": DOCUMENT_ID, "chapter_id": CHAPTER_ID, "paragraph_id": PARAGRAPH_ID, "owner": OWNER}


@pytest.fixture()
def repo(neo4j_session):
    """A repository over a fresh document/chapter/paragraph, cleaned up either side."""
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)
    neo4j_session.run(_SETUP_DOCUMENT_CYPHER, _PARAMS)
    yield MentionsRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)


def _states(repo: MentionsRepository) -> list[dict[str, object]]:
    return repo.paragraph_states(OWNER, chapter_id=CHAPTER_ID)


def test_stamping_no_verdicts_moves_a_paragraph_to_state_2(repo):
    repo.stamp(PARAGRAPH_ID, [], owner=OWNER, checked_at=_CHECKED_AT)

    assert _states(repo) == [{"id": PARAGRAPH_ID, "state": 2, "index": 0, "mentions": []}]


def test_stamping_no_verdicts_replaces_existing_mentions(repo, neo4j_session):
    neo4j_session.run(_SETUP_CHARACTER_CYPHER, {**_PARAMS, "character_id": CHARACTER_ID})
    repo.stamp(
        PARAGRAPH_ID,
        [{"character_id": CHARACTER_ID, "method": "name", "confidence": 1.0}],
        owner=OWNER,
        checked_at=_CHECKED_AT,
    )
    assert _states(repo)[0]["state"] == 3

    repo.stamp(PARAGRAPH_ID, [], owner=OWNER, checked_at=_CHECKED_AT)

    assert _states(repo)[0]["state"] == 2


SENTENCE_ID = "s-test-mentions-repository"
TOKEN_ID = "t-test-mentions-repository"
OTHER_OWNER = "acct-test-mentions-repository-other"
OTHER_DOCUMENT_ID = "d-test-mentions-repository-other"
OTHER_CHARACTER_ID = "k-test-mentions-repository-other"

_SETUP_TOKEN_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})
MERGE (s:Sentence {id: $sentence_id})-[:PART_OF {index: 0}]->(p)
MERGE (t:Token {id: $token_id, text: 'Jael'})-[:PART_OF {index: 0}]->(s)
"""

_NAMES_CYPHER = """
MATCH (:Token {id: $token_id})-[:NAMES]->(c:Chapter)
RETURN c.id AS id
"""


def _named(neo4j_session) -> list[str]:
    return [str(record["id"]) for record in neo4j_session.run(_NAMES_CYPHER, {"token_id": TOKEN_ID})]


def _stamp_with_names(repo: MentionsRepository, character_id: str, names: list[dict[str, str]]) -> None:
    repo.stamp_many(
        [
            {
                "paragraph_id": PARAGRAPH_ID,
                "verdicts": [{"character_id": character_id, "method": "name", "confidence": 1.0}],
                "checked_at": _CHECKED_AT,
                "names": names,
            }
        ],
        owner=OWNER,
    )


@pytest.fixture()
def tokened_repo(repo, neo4j_session):
    """The repository fixture plus a sentence with one token and a character."""
    neo4j_session.run(_SETUP_CHARACTER_CYPHER, {**_PARAMS, "character_id": CHARACTER_ID})
    neo4j_session.run(_SETUP_TOKEN_CYPHER, {**_PARAMS, "sentence_id": SENTENCE_ID, "token_id": TOKEN_ID})
    return repo


def test_stamping_name_links_writes_and_replaces_them(tokened_repo, neo4j_session):
    _stamp_with_names(tokened_repo, CHARACTER_ID, [{"token_id": TOKEN_ID, "character_id": CHARACTER_ID}])
    assert _named(neo4j_session) == [CHARACTER_ID]

    _stamp_with_names(tokened_repo, CHARACTER_ID, [])

    assert not _named(neo4j_session)


def test_a_name_link_to_another_owners_character_is_not_written(tokened_repo, neo4j_session):
    other = {"document_id": OTHER_DOCUMENT_ID, "owner": OTHER_OWNER, "character_id": OTHER_CHARACTER_ID}
    neo4j_session.run(_SETUP_CHARACTER_CYPHER, other)
    try:
        _stamp_with_names(tokened_repo, CHARACTER_ID, [{"token_id": TOKEN_ID, "character_id": OTHER_CHARACTER_ID}])

        assert not _named(neo4j_session)
    finally:
        neo4j_session.run(_CLEANUP_CYPHER, {**_PARAMS, **other})


def test_a_reset_forgets_the_name_links(tokened_repo, neo4j_session):
    _stamp_with_names(tokened_repo, CHARACTER_ID, [{"token_id": TOKEN_ID, "character_id": CHARACTER_ID}])

    tokened_repo.reset(OWNER, chapter_id=CHAPTER_ID)

    assert not _named(neo4j_session)


def _stamp_with_reference(repo: MentionsRepository, references: list[dict[str, str]]) -> None:
    verdict = {"character_id": CHARACTER_ID, "method": "model", "confidence": 1.0}
    repo.stamp_many(
        [{"paragraph_id": PARAGRAPH_ID, "verdicts": [verdict], "checked_at": _CHECKED_AT, "names": [], "references": references}],
        owner=OWNER,
    )


def _referred(neo4j_session) -> int:
    cypher = "MATCH (:Token {id: $id})-[r:REFERS_TO]->(:Chapter {id: $character}) RETURN count(r) AS n"
    return int(neo4j_session.run(cypher, {"id": TOKEN_ID, "character": CHARACTER_ID}).single()["n"])


def test_a_pronouns_link_is_written_apart_from_the_names_read_with_them_and_replaced(tokened_repo, neo4j_session):
    neo4j_session.run("MATCH (c:Chapter {id: $id}) SET c.title = 'Jael'", {"id": CHARACTER_ID})

    _stamp_with_reference(tokened_repo, [{"token_id": TOKEN_ID, "character_id": CHARACTER_ID}])

    assert _referred(neo4j_session) == 1
    assert not _named(neo4j_session)
    assert tokened_repo.token_names(OWNER, chapter_id=CHAPTER_ID) == {TOKEN_ID: "Jael"}

    _stamp_with_reference(tokened_repo, [])

    assert _referred(neo4j_session) == 0


def test_an_evaluation_of_the_names_leaves_the_pronouns_links(tokened_repo, neo4j_session):
    _stamp_with_reference(tokened_repo, [{"token_id": TOKEN_ID, "character_id": CHARACTER_ID}])

    _stamp_with_names(tokened_repo, CHARACTER_ID, [])

    assert _referred(neo4j_session) == 1


def test_a_reset_forgets_the_pronouns_links(tokened_repo, neo4j_session):
    _stamp_with_reference(tokened_repo, [{"token_id": TOKEN_ID, "character_id": CHARACTER_ID}])

    tokened_repo.reset(OWNER, chapter_id=CHAPTER_ID)

    assert _referred(neo4j_session) == 0


def _tag(neo4j_session) -> str | None:
    return neo4j_session.run("MATCH (t:Token {id: $id}) RETURN t.pos AS pos", {"id": TOKEN_ID}).single()["pos"]


def test_a_word_is_tagged_as_a_proper_noun(tokened_repo, neo4j_session):
    tokened_repo.tag_proper_nouns([{"token_id": TOKEN_ID, "text": "Jael"}], owner=OWNER)

    assert _tag(neo4j_session) == "PROPN"


@pytest.mark.parametrize(("text", "owner"), [("Janel", OWNER), ("Jael", OTHER_OWNER)], ids=["edited since", "another owner"])
def test_a_word_edited_since_or_of_another_owner_keeps_its_tag(tokened_repo, neo4j_session, text, owner):
    tokened_repo.tag_proper_nouns([{"token_id": TOKEN_ID, "text": text}], owner=owner)

    assert _tag(neo4j_session) is None


def test_attribution_hashes_read_back_after_they_are_stamped(repo):
    assert not repo.attribution_hashes(CHAPTER_ID, owner=OWNER)

    repo.stamp_attribution_hashes({PARAGRAPH_ID: "abc"}, owner=OWNER)

    assert repo.attribution_hashes(CHAPTER_ID, owner=OWNER) == {PARAGRAPH_ID: "abc"}


def test_a_reset_forgets_the_attribution_hashes(repo):
    repo.stamp_attribution_hashes({PARAGRAPH_ID: "abc"}, owner=OWNER)

    repo.reset(OWNER, chapter_id=CHAPTER_ID)

    assert not repo.attribution_hashes(CHAPTER_ID, owner=OWNER)


def test_another_owner_neither_reads_nor_stamps_attribution_hashes(repo):
    repo.stamp_attribution_hashes({PARAGRAPH_ID: "abc"}, owner=OWNER)

    repo.stamp_attribution_hashes({PARAGRAPH_ID: "intruder"}, owner="acct-someone-else")

    assert not repo.attribution_hashes(CHAPTER_ID, owner="acct-someone-else")
    assert repo.attribution_hashes(CHAPTER_ID, owner=OWNER) == {PARAGRAPH_ID: "abc"}


_SETUP_NAMED_PARAGRAPH_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})
MERGE (s:Sentence {id: $sentence_id})-[:PART_OF {index: 0}]->(p)
MERGE (t:Token {id: $token_id, text: 'Adams', pos: 'PROPN'})-[:PART_OF {index: 0}]->(s)
"""


@pytest.mark.parametrize(
    ("word", "outdated_id", "state", "still_valid"),
    [
        ("adams", CHARACTER_ID, 4, []),
        ("adams", "someone-else", 1, [CHARACTER_ID]),
        ("smith", CHARACTER_ID, 3, [CHARACTER_ID]),
    ],
)
def test_a_changed_name_sends_back_only_the_paragraphs_it_could_affect(
    repo, neo4j_session, word, outdated_id, state, still_valid
):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    neo4j_session.run(_SETUP_CHARACTER_CYPHER, {**_PARAMS, "character_id": CHARACTER_ID})
    neo4j_session.run(_SETUP_NAMED_PARAGRAPH_CYPHER, {**_PARAMS, "sentence_id": SENTENCE_ID, "token_id": TOKEN_ID})
    verdict = {"character_id": CHARACTER_ID, "method": "model", "confidence": 1.0}
    repo.stamp(PARAGRAPH_ID, [verdict], owner=OWNER, checked_at=_CHECKED_AT)

    repo.mark_names_stale(DOCUMENT_ID, names=[{"words": [word], "character_ids": [outdated_id]}], owner=OWNER)

    assert _states(repo)[0]["state"] == state
    verdicts = repo.paragraph_verdicts(OWNER, chapter_id=CHAPTER_ID)[PARAGRAPH_ID]
    assert [kept["character_id"] for kept in verdicts] == still_valid


def test_a_changed_name_sends_back_a_paragraph_where_spacy_missed_that_it_is_a_name(repo, neo4j_session):
    neo4j_session.run(_SETUP_NAMED_PARAGRAPH_CYPHER, {**_PARAMS, "sentence_id": SENTENCE_ID, "token_id": TOKEN_ID})
    neo4j_session.run("MATCH (t:Token {id: $token_id}) SET t.pos = 'NOUN'", {"token_id": TOKEN_ID})
    repo.stamp(PARAGRAPH_ID, [], owner=OWNER, checked_at=_CHECKED_AT)

    repo.mark_names_stale(DOCUMENT_ID, names=[{"words": ["adams"], "character_ids": [CHARACTER_ID]}], owner=OWNER)

    assert _states(repo)[0]["state"] == 1


def test_a_new_name_sends_back_a_paragraph_that_mentioned_nobody(repo, neo4j_session):
    neo4j_session.run(_SETUP_NAMED_PARAGRAPH_CYPHER, {**_PARAMS, "sentence_id": SENTENCE_ID, "token_id": TOKEN_ID})
    repo.stamp(PARAGRAPH_ID, [], owner=OWNER, checked_at=_CHECKED_AT)

    repo.mark_names_stale(DOCUMENT_ID, names=[{"words": ["adams"], "character_ids": [CHARACTER_ID]}], owner=OWNER)

    assert _states(repo)[0]["state"] == 1
