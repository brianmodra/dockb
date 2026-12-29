"""Tests for ParagraphRepository."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from dockb.models.base import DataState
from dockb.models.formatting import Decoration, Family, Style
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence

_OWNER = "acct-1"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def manuscript_calls(mock_session: MagicMock) -> list[Any]:
    """The session.run() calls, without those for the passage index, which `tests/integration/test_passage_index.py` covers."""
    return [
        call for call in mock_session.run.call_args_list if not any(label in call.args[0] for label in (":Passage", ":ParagraphEmbedding"))
    ]


def extract_call(mock_session: MagicMock, call_index: int = 0) -> tuple[str, dict[str, Any]]:
    """Return (cypher, params_dict) from the *call_index*-th session.run() call that writes or reads the manuscript."""
    call = manuscript_calls(mock_session)[call_index]
    cypher: str = call.args[0]
    if len(call.args) > 1:
        params: dict[str, Any] = call.args[1]
    else:
        params = call.kwargs
    return cypher, params


def assert_child_dict(actual: dict[str, Any], expected: dict[str, Any], index: int) -> None:
    for key, val in expected.items():
        assert actual[key] == val, f"child[{index}].{key}"
    assert actual.get("index") == index, f"child[{index}].index"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSaveNewParagraph:
    """Behaviour when paragraph.state == DataState.NEW."""

    def test_merges_paragraph_node_and_unwinds_sentences(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        paragraph.sentences.append(Sentence(text="Hello world."))

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "MATCH (c:Chapter" in cypher
        assert "MERGE (p:Paragraph" in cypher
        assert "UNWIND $sentences" in cypher
        assert "MERGE (sent:Sentence" in cypher
        assert "MERGE (sent)-[r:PART_OF]->(p)" in cypher
        assert "SET r.index" in cypher

    def test_passes_chapter_and_paragraph_ids(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["chapter_id"] == "ch1"

    def test_passes_the_manual_speakers(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        paragraph.manual_speakers = ["1:Mary@3fa2"]

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "p.manual_speakers = $manual_speakers" in cypher
        assert params["manual_speakers"] == ["1:Mary@3fa2"]

    def test_batched_writes_pass_the_manual_speakers(self, paragraph_repo, neo4j_session):
        paragraph = Paragraph(id="p1", state=DataState.CHANGED, manual_speakers=["1:Mary@3fa2"])

        paragraph_repo.save_many([(paragraph, {"chapter_id": "c1", "owner": _OWNER})])

        cypher, params = extract_call(neo4j_session)
        assert "p.manual_speakers = row.manual_speakers" in cypher
        assert params["rows"][0]["manual_speakers"] == ["1:Mary@3fa2"]

    def test_passes_the_layout(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        paragraph.layout_kind = "quoted"
        paragraph.layout_variant = "writing"

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "SET p.layout_kind = $layout_kind, p.layout_variant = $layout_variant" in cypher
        assert params["layout_kind"] == "quoted"
        assert params["layout_variant"] == "writing"
        assert params["paragraph_id"] == paragraph.id

    def test_passes_sentence_ids(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        sent = Sentence(text="Hello world.")
        paragraph.sentences.append(sent)

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        sentences = params["sentences"]
        assert len(sentences) == 1
        assert sentences[0]["id"] == sent.id
        assert "text" not in sentences[0]

    def test_preserves_sentence_order(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        sent_a = Sentence(text="First.")
        sent_b = Sentence(text="Second.")
        paragraph.sentences.append(sent_a)
        paragraph.sentences.append(sent_b)

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        sentences = params["sentences"]
        assert len(sentences) == 2
        assert sentences[0]["id"] == sent_a.id
        assert sentences[0]["index"] == 0
        assert sentences[1]["id"] == sent_b.id
        assert sentences[1]["index"] == 1

    def test_does_not_include_orphan_cleanup(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        paragraph.sentences.append(Sentence(text="Hello."))

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" not in cypher or "DETACH DELETE" not in cypher


class TestSaveChangedParagraph:
    """Behaviour when paragraph.state == DataState.CHANGED."""

    def test_includes_orphan_cleanup(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.CHANGED
        paragraph.sentences.append(Sentence(text="Hello."))

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" in cypher
        assert "DETACH DELETE orphan" in cypher

    def test_passes_only_current_sentences_after_removal(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.CHANGED
        sent_a = Sentence(text="Hello.")
        sent_b = Sentence(text="Goodbye.")
        paragraph.sentences.append(sent_a)
        paragraph.sentences.append(sent_b)
        paragraph.delete_child(sent_a.id)

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        sentences = params["sentences"]
        assert len(sentences) == 1
        assert sentences[0]["id"] == sent_b.id
        assert sentences[0]["index"] == 0

    def test_marks_the_mention_verdicts_stale(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.CHANGED
        paragraph.sentences.append(Sentence(text="Hello."))

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "(p)-[m:MENTIONS]->()" in cypher
        assert "SET m.stale = true" in cypher
        assert "SET p.mentions_checked_at = null" in cypher

    def test_new_paragraph_leaves_mentions_alone(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW
        paragraph.sentences.append(Sentence(text="Hello."))

        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "MENTIONS" not in cypher


class TestSaveDeletedParagraph:  # pylint: disable=too-few-public-methods
    """Behaviour when paragraph.state == DataState.DELETED."""

    def test_detach_deletes_the_paragraph(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.DELETED
        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "DETACH DELETE" in cypher
        assert params["paragraph_id"] == paragraph.id

    def test_deletes_the_paragraphs_utterances(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.DELETED
        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)" in cypher
        assert "DETACH DELETE u, t, s, p" in cypher


class TestSaveSkipStates:  # pylint: disable=too-few-public-methods
    """States that should NOT call session.run()."""

    @pytest.mark.parametrize("state", [DataState.SYNC, DataState._])
    def test_skips_run(self, state, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = state
        paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)
        neo4j_session.run.assert_not_called()


class TestSaveDirtyParagraph:  # pylint: disable=too-few-public-methods
    """Dirty flag guard."""

    def test_raises_value_error(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.dirty = True
        paragraph.state = DataState.CHANGED
        with pytest.raises(ValueError, match="(?i)dirty"):
            paragraph_repo.save(paragraph, chapter_id="ch1", owner=_OWNER)
        neo4j_session.run.assert_not_called()


class TestSaveMany:
    """save_many() — one UNWIND query per data state."""

    def test_batches_new_paragraphs_into_one_run(self, paragraph_repo, neo4j_session):
        p1 = Paragraph(id="p1", state=DataState.NEW)
        p2 = Paragraph(id="p2", state=DataState.NEW)
        p1.sentences.append(Sentence(text="Hello."))

        paragraph_repo.save_many(
            [
                (p1, {"chapter_id": "c1", "owner": _OWNER}),
                (p2, {"chapter_id": "c1", "owner": _OWNER}),
            ]
        )

        assert neo4j_session.run.call_count == 1
        cypher, params = extract_call(neo4j_session)
        assert "UNWIND $rows AS row" in cypher
        rows = params["rows"]
        assert [r["paragraph_id"] for r in rows] == ["p1", "p2"]
        assert rows[0]["chapter_id"] == "c1"
        assert rows[0]["sentences"]

    def test_changed_batch_includes_orphan_cleanup(self, paragraph_repo, neo4j_session):
        p = Paragraph(id="p1", state=DataState.CHANGED)
        p.sentences.append(Sentence(text="Hello."))

        paragraph_repo.save_many([(p, {"chapter_id": "c1", "owner": _OWNER})])

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" in cypher
        assert "DETACH DELETE orphan" in cypher

    def test_changed_batch_marks_the_mention_verdicts_stale(self, paragraph_repo, neo4j_session):
        p = Paragraph(id="p1", state=DataState.CHANGED)
        p.sentences.append(Sentence(text="Hello."))

        paragraph_repo.save_many([(p, {"chapter_id": "c1", "owner": _OWNER})])

        cypher, _ = extract_call(neo4j_session)
        assert "SET m.stale = true" in cypher
        assert "SET p.mentions_checked_at = null" in cypher

    def test_deleted_batch_detaches_each_paragraph(self, paragraph_repo, neo4j_session):
        p1 = Paragraph(id="p1", state=DataState.DELETED)
        p2 = Paragraph(id="p2", state=DataState.DELETED)

        paragraph_repo.save_many(
            [
                (p1, {"chapter_id": "c1", "owner": _OWNER}),
                (p2, {"chapter_id": "c2", "owner": _OWNER}),
            ]
        )

        cypher, params = extract_call(neo4j_session)
        assert "DETACH DELETE" in cypher
        assert [r["paragraph_id"] for r in params["rows"]] == ["p1", "p2"]

    def test_deleted_batch_deletes_each_paragraphs_utterances(self, paragraph_repo, neo4j_session):
        paragraph_repo.save_many([(Paragraph(id="p1", state=DataState.DELETED), {"chapter_id": "c1", "owner": _OWNER})])

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)" in cypher
        assert "DETACH DELETE u, t, s, p" in cypher

    def test_separates_states_into_separate_runs(self, paragraph_repo, neo4j_session):
        new = Paragraph(id="p1", state=DataState.NEW)
        changed = Paragraph(id="p2", state=DataState.CHANGED)

        paragraph_repo.save_many(
            [
                (new, {"chapter_id": "c1", "owner": _OWNER}),
                (changed, {"chapter_id": "c1", "owner": _OWNER}),
            ]
        )

        assert [extract_call(neo4j_session, i)[1]["rows"][0]["paragraph_id"] for i in (0, 1)] == ["p1", "p2"]

    def test_raises_on_dirty_entry_without_running(self, paragraph_repo, neo4j_session):
        dirty = Paragraph(id="p1", state=DataState.NEW)
        dirty.dirty = True
        with pytest.raises(ValueError, match="(?i)dirty"):
            paragraph_repo.save_many([(dirty, {"chapter_id": "c1", "owner": _OWNER})])
        neo4j_session.run.assert_not_called()

    def test_skips_sync_entries(self, paragraph_repo, neo4j_session):
        p = Paragraph(id="p1", state=DataState.SYNC)
        paragraph_repo.save_many([(p, {"chapter_id": "c1", "owner": _OWNER})])
        neo4j_session.run.assert_not_called()


# ---------------------------------------------------------------------------
# list_by_chapter
# ---------------------------------------------------------------------------


class TestListByChapter:
    """Behaviour of ParagraphRepository.list_by_chapter()."""

    def test_returns_ids(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "p-1"}, {"id": "p-2"}]
        result = paragraph_repo.list_by_chapter("ch-1", _OWNER)
        assert result == [{"id": "p-1"}, {"id": "p-2"}]

    def test_returns_empty_list_when_no_paragraphs(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = []
        result = paragraph_repo.list_by_chapter("ch-1", _OWNER)
        assert result == []

    def test_passes_chapter_id(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = []
        paragraph_repo.list_by_chapter("ch-999", _OWNER)
        _, params = extract_call(neo4j_session)
        assert params["chapter_id"] == "ch-999"


# ---------------------------------------------------------------------------
# load
# ---------------------------------------------------------------------------


class TestLoadParagraph:
    """Behaviour of ParagraphRepository.load()."""

    def test_returns_none_when_not_found(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert paragraph_repo.load("nonexistent", _OWNER) is None

    def test_returns_none_when_first_record_has_null_id(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"paragraph_id": None}]
        assert paragraph_repo.load("p-1", _OWNER) is None

    def test_returns_paragraph_with_sentences(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "paragraph_id": "p-1",
                "sentence_id": "s-1",
                "sentence_index": 0,
                "token_id": "t-1",
                "token_index": 0,
                "token_text": "Hello",
                "token_type": "word",
                "token_trailing_ws": " ",
                "token_pos": "NOUN",
                "token_lemma": "hello",
                "token_is_digit": False,
                "token_like_num": False,
                "token_is_alpha": True,
                "token_is_stop": False,
                "token_style": "italic",
                "token_weight": "normal",
                "token_family": "monospace",
                "token_size": "2em",
                "token_decoration": "underline",
            }
        ]
        p = paragraph_repo.load("p-1", _OWNER)
        assert p is not None
        assert p.id == "p-1"
        assert len(p.sentences) == 1
        assert p.sentences[0].id == "s-1"
        assert len(p.sentences[0].tokens) == 1
        assert p.sentences[0].tokens[0].text == "Hello"
        assert p.sentences[0].tokens[0].style is Style.ITALIC
        assert p.sentences[0].tokens[0].family is Family.MONOSPACE
        assert p.sentences[0].tokens[0].size == "2em"
        assert p.sentences[0].tokens[0].decoration is Decoration.UNDERLINE
        cypher, _ = extract_call(neo4j_session)
        assert "t.decoration AS token_decoration" in cypher

    def test_loads_the_manual_speakers_from_graph(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"paragraph_id": "p-1", "paragraph_manual_speakers": ["1:Mary@3fa2"]}]
        p = paragraph_repo.load("p-1", _OWNER)
        assert p is not None and p.manual_speakers == ["1:Mary@3fa2"]
        cypher, _ = extract_call(neo4j_session)
        assert "p.manual_speakers AS paragraph_manual_speakers" in cypher

    def test_loads_no_manual_speakers_when_the_graph_has_none(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"paragraph_id": "p-1"}]
        p = paragraph_repo.load("p-1", _OWNER)
        assert p is not None and not p.manual_speakers

    def test_sets_state_to_sync(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"paragraph_id": "p-1"}]
        p = paragraph_repo.load("p-1", _OWNER)
        assert p.state == DataState.SYNC

    def test_loads_the_layout_from_graph(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"paragraph_id": "p-1", "paragraph_layout_kind": "quoted", "paragraph_layout_variant": "reading"},
        ]
        p = paragraph_repo.load("p-1", _OWNER)
        assert p is not None and (p.layout_kind, p.layout_variant) == ("quoted", "reading")

    def test_loads_a_normal_layout_when_the_graph_has_none(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"paragraph_id": "p-1"}]
        p = paragraph_repo.load("p-1", _OWNER)
        assert p is not None and (p.layout_kind, p.layout_variant) == ("normal", "")


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


class TestOwnershipScoping:
    """A paragraph is reached only through its chapter's document, so every query
    carries the owner: without it, any caller naming any paragraph id would be handed
    another account's sentences and tokens."""

    def test_new_matches_the_chapter_through_an_owned_document(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.NEW

        paragraph_repo.save(paragraph, chapter_id="ch-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_delete_joins_to_the_owning_document(self, paragraph_repo, neo4j_session, paragraph):
        paragraph.state = DataState.DELETED

        paragraph_repo.save(paragraph, chapter_id="ch-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_load_joins_to_the_owning_document(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = []

        paragraph_repo.load("p-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_list_by_chapter_matches_the_chapter_through_an_owned_document(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = []

        paragraph_repo.list_by_chapter("ch-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER


class TestOwnsChapter:
    """``owns_chapter`` answers whether the caller may write beneath this chapter.

    This is the question the create path asks before writing, because the write itself
    cannot report its own failure.
    """

    def test_true_when_the_chapter_hangs_under_an_owned_document(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"owned": 1}]

        assert paragraph_repo.owns_chapter("ch-1", _OWNER) is True

        cypher, params = extract_call(neo4j_session)
        assert "(n:Chapter {id: $id})" in cypher
        assert "(d:Document {owner: $owner})" in cypher
        assert params == {"id": "ch-1", "owner": _OWNER}

    def test_false_when_no_such_chapter_is_owned(self, paragraph_repo, neo4j_session):
        neo4j_session.run.return_value = [{"owned": 0}]

        assert paragraph_repo.owns_chapter("ch-1", _OWNER) is False
