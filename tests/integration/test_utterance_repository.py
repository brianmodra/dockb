"""Integration test: writing a chapter's utterances against a live graph.

``SentenceRepository.write_utterances`` is a delete followed by one batched
statement whose row cardinality matters: replacing spans and the deterministic
speaker must leave other methods' edges alone, and a row without spans must
still write its speaker. A mocked session only records the parameters.
"""

import pytest

from dockb.models.base import DataState
from dockb.models.paragraph import Paragraph
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.repositories.paragraph_repository import ParagraphRepository
from dockb.repositories.sentence_repository import SentenceRepository

pytestmark = pytest.mark.integration

OWNER = "acct-test-utterance-repository"
DOCUMENT_ID = "d-test-utterance-repository"
CHAPTER_ID = "c-test-utterance-repository"
PARAGRAPH_ID = "p-test-utterance-repository"
SENTENCE_ID = "s-test-utterance-repository"
MARY = "k-test-utterance-repository-mary"
JOHN = "k-test-utterance-repository-john"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (ch:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(ch)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE d, ch, p, s, u, t
"""

_SETUP_CYPHER = """
MERGE (d:Document {id: $document_id, owner: $owner})
MERGE (ch:Chapter {id: $chapter_id, category: 'Chapter'})
MERGE (p:Paragraph {id: $paragraph_id})
MERGE (s:Sentence {id: $sentence_id})
MERGE (mary:Chapter {id: $mary, category: 'Character', title: 'Mary'})
MERGE (john:Chapter {id: $john, category: 'Character', title: 'John'})
MERGE (ch)-[:PART_OF {index: 0}]->(d)
MERGE (mary)-[:PART_OF {index: 1}]->(d)
MERGE (john)-[:PART_OF {index: 2}]->(d)
MERGE (p)-[:PART_OF {index: 0}]->(ch)
MERGE (s)-[:PART_OF {index: 0}]->(p)
"""

_MODEL_EDGE_CYPHER = """
MATCH (u:Utterance {id: $utterance_id}), (c:Chapter {id: $character_id})
CREATE (u)-[:SPOKEN_BY {method: 'model', confidence: 0.9}]->(c)
"""

_EDGES_CYPHER = """
MATCH (u:Utterance {id: $utterance_id})-[spoken:SPOKEN_BY]->(c:Chapter)
RETURN spoken.method AS method, c.id AS character_id
ORDER BY method
"""

_SPANS_CYPHER = """
MATCH (u:Utterance {id: $utterance_id})-[r:SPANS]->(s:Sentence)
RETURN s.id AS sentence_id, r.start_token AS start_token, r.end_token AS end_token
"""

_UTTERANCE_IDS_CYPHER = """
MATCH (u:Utterance)-[:PART_OF]->(:Paragraph {id: $paragraph_id})
RETURN u.id AS id ORDER BY id
"""

_PARAMS = {
    "document_id": DOCUMENT_ID,
    "chapter_id": CHAPTER_ID,
    "paragraph_id": PARAGRAPH_ID,
    "sentence_id": SENTENCE_ID,
    "owner": OWNER,
    "mary": MARY,
    "john": JOHN,
}


def _row(utterance_id: str, character_id: str, method: str, *, spans: bool = True) -> dict[str, object]:
    return {
        "id": utterance_id,
        "paragraph_id": PARAGRAPH_ID,
        "ordinal": 1,
        "text": "Hello,",
        "text_hash": "abcd",
        "checked_at": "2026-12-02T00:00:00+00:00",
        "spans": [{"sentence_id": SENTENCE_ID, "start_token": 1, "end_token": 2}] if spans else [],
        "speaker": {"character_id": character_id, "method": method, "confidence": 1.0, "reference": "x"},
        "manual": None,
    }


@pytest.fixture()
def repo(neo4j_session):
    """A sentence repository over a fresh paragraph and two characters, cleaned up either side."""
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)
    neo4j_session.run("MATCH (k:Chapter) WHERE k.id IN [$mary, $john] DETACH DELETE k", _PARAMS)
    neo4j_session.run(_SETUP_CYPHER, _PARAMS)
    yield SentenceRepository(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, _PARAMS)
    neo4j_session.run("MATCH (k:Chapter) WHERE k.id IN [$mary, $john] DETACH DELETE k", _PARAMS)


def _edges(neo4j_session, utterance_id: str) -> list[tuple[str, str]]:
    return [(record["method"], record["character_id"]) for record in neo4j_session.run(_EDGES_CYPHER, utterance_id=utterance_id)]


def test_rewriting_replaces_the_deterministic_speaker_and_keeps_the_models(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    neo4j_session.run(_MODEL_EDGE_CYPHER, utterance_id="u-1", character_id=MARY)

    repo.write_utterances(CHAPTER_ID, [_row("u-1", JOHN, "pronoun")], owner=OWNER)

    assert _edges(neo4j_session, "u-1") == [("model", MARY), ("pronoun", JOHN)]


def test_two_methods_naming_the_same_character_are_two_edges(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    neo4j_session.run(_MODEL_EDGE_CYPHER, utterance_id="u-1", character_id=MARY)

    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    assert _edges(neo4j_session, "u-1") == [("model", MARY), ("name", MARY)]


def test_rewriting_replaces_the_spans(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    moved = _row("u-1", MARY, "name")
    moved["spans"] = [{"sentence_id": SENTENCE_ID, "start_token": 4, "end_token": 6}]

    repo.write_utterances(CHAPTER_ID, [moved], owner=OWNER)

    spans = [dict(record) for record in neo4j_session.run(_SPANS_CYPHER, utterance_id="u-1")]
    assert spans == [{"sentence_id": SENTENCE_ID, "start_token": 4, "end_token": 6}]


def test_a_row_without_spans_still_writes_its_speaker(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name", spans=False)], owner=OWNER)

    assert _edges(neo4j_session, "u-1") == [("name", MARY)]


def test_utterances_no_row_carries_are_deleted(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name"), _row("u-2", JOHN, "name")], owner=OWNER)

    repo.write_utterances(CHAPTER_ID, [_row("u-2", JOHN, "name")], owner=OWNER)

    ids = [record["id"] for record in neo4j_session.run(_UTTERANCE_IDS_CYPHER, paragraph_id=PARAGRAPH_ID)]
    assert ids == ["u-2"]


def test_deleting_the_paragraph_deletes_its_utterances(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    ParagraphRepository(neo4j_session).save(Paragraph(id=PARAGRAPH_ID, state=DataState.DELETED), chapter_id=CHAPTER_ID, owner=OWNER)

    assert not list(neo4j_session.run("MATCH (u:Utterance {id: 'u-1'}) RETURN u"))


def test_reset_deletes_the_chapters_utterances(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    repo.reset_dialogue(CHAPTER_ID, owner=OWNER)

    assert not list(neo4j_session.run(_UTTERANCE_IDS_CYPHER, paragraph_id=PARAGRAPH_ID))


def test_loading_returns_the_utterance_and_each_verdict_with_its_title_sorted_by_method(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    neo4j_session.run(_MODEL_EDGE_CYPHER, utterance_id="u-1", character_id=JOHN)

    record = repo.load_utterance("u-1", owner=OWNER)

    assert record == UtteranceRecord(
        id="u-1",
        paragraph_id=PARAGRAPH_ID,
        ordinal=1,
        text="Hello,",
        text_hash="abcd",
        edges=(
            SpeakerEdge(character_id=JOHN, title="John", method="model", confidence=0.9),
            SpeakerEdge(character_id=MARY, title="Mary", method="name", confidence=1.0, reference="x"),
        ),
    )


def test_loading_an_unresolved_verdict_gives_no_title(repo):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", "unresolved", "unresolved")], owner=OWNER)

    record = repo.load_utterance("u-1", owner=OWNER)

    assert record is not None
    assert record.edges == (SpeakerEdge(character_id="unresolved", title=None, method="unresolved", confidence=1.0, reference="x"),)


def test_loading_another_owners_or_a_missing_utterance_gives_none(repo):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    assert repo.load_utterance("u-2", owner=OWNER) is None
    assert repo.load_utterance("u-1", owner="acct-someone-else") is None


def test_a_manual_correction_is_written_and_removed_with_its_entry(repo, neo4j_session):
    corrected = {**_row("u-1", MARY, "name"), "manual": {"character_id": JOHN, "text_changed": True}}
    repo.write_utterances(CHAPTER_ID, [corrected], owner=OWNER)
    neo4j_session.run(_MODEL_EDGE_CYPHER, utterance_id="u-1", character_id=MARY)

    record = repo.load_utterance("u-1", owner=OWNER)
    assert record is not None
    assert SpeakerEdge(character_id=JOHN, title="John", method="manual", confidence=1.0, text_changed=True) in record.edges

    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    assert _edges(neo4j_session, "u-1") == [("model", MARY), ("name", MARY)]


def test_a_model_speaker_replaces_the_previous_one_and_keeps_the_others(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    model = {"utterance_id": "u-1", "character_id": MARY, "confidence": 0.8, "overrides_manual": False, "reason": ""}
    repo.stamp_model_speakers([model], owner=OWNER)

    repo.stamp_model_speakers([{**model, "character_id": JOHN, "overrides_manual": True, "reason": "r"}], owner=OWNER)

    assert _edges(neo4j_session, "u-1") == [("model", JOHN), ("name", MARY)]
    (record,) = repo.list_utterances(CHAPTER_ID, owner=OWNER)
    assert SpeakerEdge(character_id=JOHN, title="John", method="model", confidence=0.8, overrides_manual=True, reason="r") in record.edges


def test_a_model_speaker_for_another_owners_utterance_is_not_written(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    repo.stamp_model_speakers(
        [{"utterance_id": "u-1", "character_id": JOHN, "confidence": 0.9, "overrides_manual": False, "reason": ""}],
        owner="acct-someone-else",
    )

    assert _edges(neo4j_session, "u-1") == [("name", MARY)]


def test_clearing_model_speakers_keeps_the_other_verdicts_and_the_other_owners(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    neo4j_session.run(_MODEL_EDGE_CYPHER, utterance_id="u-1", character_id=JOHN)

    repo.clear_model_speakers(["u-1"], owner="acct-someone-else")
    assert _edges(neo4j_session, "u-1") == [("model", JOHN), ("name", MARY)]

    repo.clear_model_speakers(["u-1"], owner=OWNER)
    assert _edges(neo4j_session, "u-1") == [("name", MARY)]


def test_utterance_tokens_are_the_tokens_inside_the_spans(repo, neo4j_session):
    neo4j_session.run(
        """
        MATCH (s:Sentence {id: $sentence_id})
        UNWIND range(0, 3) AS i
        CREATE (t:Token {id: $sentence_id + '-t' + toString(i)})-[:PART_OF {index: i}]->(s)
        """,
        sentence_id=SENTENCE_ID,
    )
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    tokens = repo.utterance_tokens(CHAPTER_ID, owner=OWNER)

    assert {utterance_id: sorted(ids) for utterance_id, ids in tokens.items()} == {"u-1": [f"{SENTENCE_ID}-t1", f"{SENTENCE_ID}-t2"]}


def test_listing_the_documents_utterances_groups_them_by_chapter_with_their_verdicts(repo, neo4j_session):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    neo4j_session.run(_MODEL_EDGE_CYPHER, utterance_id="u-1", character_id=JOHN)

    grouped = repo.list_document_utterances(DOCUMENT_ID, owner=OWNER)

    assert list(grouped) == [CHAPTER_ID]
    (record,) = grouped[CHAPTER_ID]
    assert record.id == "u-1"
    assert [(edge.method, edge.character_id, edge.title) for edge in record.edges] == [
        ("model", JOHN, "John"),
        ("name", MARY, "Mary"),
    ]


def test_listing_another_owners_document_gives_no_utterances(repo):
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)

    assert repo.list_document_utterances(DOCUMENT_ID, owner="acct-someone-else") == {}


def test_manuscript_paragraphs_list_the_utterances_that_run_through_them(repo, neo4j_session):
    neo4j_session.run(
        """
        MATCH (ch:Chapter {id: $chapter_id}), (mary:Chapter {id: $mary})
        CREATE (second:Paragraph {id: $paragraph_id + '-2'})-[:PART_OF {index: 1}]->(ch)
        CREATE (:Sentence {id: $paragraph_id + '-s2'})-[:PART_OF {index: 0}]->(second)
        CREATE (:Paragraph {id: $paragraph_id + '-3'})-[:PART_OF {index: 2}]->(ch)
        CREATE (:Paragraph {id: $paragraph_id + '-sheet'})-[:PART_OF {index: 0}]->(mary)
        """,
        **_PARAMS,
    )
    repo.write_utterances(CHAPTER_ID, [_row("u-1", MARY, "name")], owner=OWNER)
    neo4j_session.run(
        "MATCH (u:Utterance {id: 'u-1'}), (s:Sentence {id: $id}) CREATE (u)-[:SPANS {start_token: 0, end_token: 0}]->(s)",
        id=f"{PARAGRAPH_ID}-s2",
    )

    assert repo.manuscript_paragraph_utterances(DOCUMENT_ID, owner=OWNER) == {
        PARAGRAPH_ID: ["u-1"],
        f"{PARAGRAPH_ID}-2": ["u-1"],
        f"{PARAGRAPH_ID}-3": [],
    }
    assert repo.manuscript_paragraph_utterances(DOCUMENT_ID, owner="acct-someone-else") == {}


def test_a_quote_marked_not_dialogue_reads_back_with_no_speaker_title(repo):
    row = {**_row("u-1", MARY, "name"), "manual": {"character_id": "unresolved", "text_changed": False}}

    repo.write_utterances(CHAPTER_ID, [row], owner=OWNER)

    manual = next(edge for edge in repo.load_utterance("u-1", owner=OWNER).edges if edge.method == "manual")
    assert manual == SpeakerEdge(character_id="unresolved", title=None, method="manual", confidence=1.0)


def test_an_unknown_speaker_reads_back_until_another_choice_replaces_it(repo):
    unknown = {"character_id": "unresolved", "text_changed": False, "speaker_unknown": True}
    not_dialogue = {**unknown, "speaker_unknown": False}

    for manual in (unknown, not_dialogue):
        repo.write_utterances(CHAPTER_ID, [{**_row("u-1", MARY, "name"), "manual": manual}], owner=OWNER)

        edge = next(edge for edge in repo.load_utterance("u-1", owner=OWNER).edges if edge.method == "manual")
        assert edge.speaker_unknown is manual["speaker_unknown"]


def test_a_paragraphs_utterances_are_listed_in_order_and_only_for_their_owner(repo):
    second = {**_row("u-2", JOHN, "name"), "ordinal": 2}
    repo.write_utterances(CHAPTER_ID, [second, _row("u-1", MARY, "name")], owner=OWNER)

    assert [record.id for record in repo.list_paragraph_utterances(PARAGRAPH_ID, owner=OWNER)] == ["u-1", "u-2"]
    assert repo.list_paragraph_utterances(PARAGRAPH_ID, owner="acct-someone-else") == []
