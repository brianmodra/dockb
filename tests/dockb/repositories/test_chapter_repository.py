"""Tests for ChapterRepository."""

# pylint: disable=too-many-lines

from typing import Any
from unittest.mock import MagicMock

import pytest
from neo4j.exceptions import TransientError

from dockb.models.base import DataState
from dockb.models.formatting import Decoration, Family, Style
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import SceneBreak

_OWNER = "acct-1"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def extract_call(mock_session: MagicMock, call_index: int = 0) -> tuple[str, dict[str, Any]]:
    """Return (cypher, params_dict) from the *call_index*-th session.run() call."""
    call = mock_session.run.call_args_list[call_index]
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


class TestSaveNewChapter:
    """Behaviour when chapter.state == DataState.NEW."""

    def test_merges_chapter_node_and_unwinds_paragraphs(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter.paragraphs.append(Paragraph(text="First paragraph."))

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "MATCH (d:Document" in cypher
        assert "MERGE (c:Chapter" in cypher
        assert "SET c.title = $title" in cypher
        assert "UNWIND $paragraphs" in cypher
        assert "MERGE (para:Paragraph" in cypher
        assert "MERGE (para)-[r:PART_OF]->(c)" in cypher
        assert "SET r.index" in cypher

    def test_passes_document_and_chapter_ids(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["document_id"] == "d1"
        assert params["chapter_id"] == chapter.id
        assert params["title"] == chapter.title

    def test_passes_act(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter.act = "Act I"

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["act"] == "Act I"

    def test_passes_the_pov_id(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter.pov = "k1"

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "c.pov = $pov" in cypher
        assert params["pov"] == "k1"

    def test_passes_the_character_properties(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter.category = "Character"
        chapter.first_name = "Kiral"
        chapter.surname = "Karakas"
        chapter.middle_names = ["Edgar", "John"]
        chapter.nicknames = ["Adams", "Jer"]
        chapter.age = 34
        chapter.location = "York"
        chapter.gender = "male"

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "SET c.first_name = $first_name" in cypher
        assert "c.nicknames = $nicknames" in cypher
        assert "c.gender = $gender" in cypher
        assert params["first_name"] == "Kiral"
        assert params["surname"] == "Karakas"
        assert params["middle_names"] == ["Edgar", "John"]
        assert params["nicknames"] == ["Adams", "Jer"]
        assert params["age"] == 34
        assert params["location"] == "York"
        assert params["gender"] == "male"

    def test_character_properties_default_to_empty(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["first_name"] == ""
        assert params["middle_names"] == []
        assert params["age"] is None
        assert params["gender"] is None

    def test_passes_category(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter.category = "Character"

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["category"] == "Character"

    def test_sets_category_property(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "c.category = $category" in cypher

    def test_sets_document_id_and_title_key(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter.title = "Intro"

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "c.title_key = toLower($title)" in cypher
        assert "c.document_id = $document_id" in cypher

    def test_passes_paragraph_ids(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        para = Paragraph(text="First paragraph.")
        chapter.paragraphs.append(para)

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        paragraphs = params["paragraphs"]
        assert len(paragraphs) == 1
        assert paragraphs[0]["id"] == para.id
        assert "text" not in paragraphs[0]

    def test_preserves_paragraph_order(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        para_a = Paragraph(text="First.")
        para_b = Paragraph(text="Second.")
        chapter.paragraphs.append(para_a)
        chapter.paragraphs.append(para_b)

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        paragraphs = params["paragraphs"]
        assert len(paragraphs) == 2
        assert paragraphs[0]["id"] == para_a.id
        assert paragraphs[0]["index"] == 0
        assert paragraphs[1]["id"] == para_b.id
        assert paragraphs[1]["index"] == 1

    def test_does_not_include_orphan_cleanup(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW
        chapter.paragraphs.append(Paragraph(text="Hello."))

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" not in cypher or "DETACH DELETE" not in cypher

    def test_sets_chapter_document_edge_index(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER, index=2)

        cypher, params = extract_call(neo4j_session)
        assert "MERGE (c)-[rc:PART_OF]->(d)" in cypher
        assert "SET rc.index = $index" in cypher
        assert params["index"] == 2

    def test_defaults_index_to_zero(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["index"] == 0

    def test_reindexes_later_chapters(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER, index=1)

        cypher, _ = extract_call(neo4j_session)
        assert "other.id <> c.id" in cypher
        assert "er.index >= $index" in cypher
        assert "SET e.index = e.index + 1" in cypher


class TestSaveChangedChapter:
    """Behaviour when chapter.state == DataState.CHANGED."""

    def test_orphan_paragraphs_take_their_utterances_with_them(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.CHANGED
        chapter.paragraphs.append(Paragraph(text="Hello."))

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(orphan)" in cypher
        assert "DETACH DELETE orphan, u, s, t" in cypher

    def test_changed_sets_document_id_and_title_key(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.CHANGED
        chapter.title = "Intro"

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "c.title_key = toLower($title)" in cypher
        assert "c.document_id = $document_id" in cypher

    def test_changed_persists_category(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.CHANGED
        chapter.category = "Character"

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "c.category = $category" in cypher
        assert params["category"] == "Character"

    def test_passes_only_current_paragraphs_after_removal(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.CHANGED
        para_a = Paragraph(text="Hello.")
        para_b = Paragraph(text="Goodbye.")
        chapter.paragraphs.append(para_a)
        chapter.paragraphs.append(para_b)
        chapter.delete_child(para_a.id)

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        paragraphs = params["paragraphs"]
        assert len(paragraphs) == 1
        assert paragraphs[0]["id"] == para_b.id
        assert paragraphs[0]["index"] == 0


class TestSaveDeletedChapter:  # pylint: disable=too-few-public-methods
    """Behaviour when chapter.state == DataState.DELETED."""

    def test_detach_deletes_the_chapter_and_its_utterances(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.DELETED
        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)" in cypher
        assert "DETACH DELETE sb, u, t, s, p, c" in cypher
        assert params["chapter_id"] == chapter.id


class TestSaveSkipStates:  # pylint: disable=too-few-public-methods
    """States that should NOT call session.run()."""

    @pytest.mark.parametrize("state", [DataState.SYNC, DataState._])
    def test_skips_run(self, state, chapter_repo, neo4j_session, chapter):
        chapter.state = state
        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)
        neo4j_session.run.assert_not_called()


class TestSaveDirtyChapter:  # pylint: disable=too-few-public-methods
    """Dirty flag guard."""

    def test_raises_value_error(self, chapter_repo, neo4j_session, chapter):
        chapter.dirty = True
        chapter.state = DataState.CHANGED
        with pytest.raises(ValueError, match="(?i)dirty"):
            chapter_repo.save(chapter, document_id="d1", owner=_OWNER)
        neo4j_session.run.assert_not_called()


# ---------------------------------------------------------------------------
# list_by_document
# ---------------------------------------------------------------------------


class TestListByDocument:
    """Behaviour of ChapterRepository.list_by_document()."""

    def test_returns_id_title_and_index(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "ch-1", "title": "Chapter 1", "act": "", "category": "Chapter", "index": 0, "pov": ""},
            {"id": "ch-2", "title": "Chapter 2", "act": "", "category": "Chapter", "index": 1, "pov": ""},
        ]
        result = chapter_repo.list_by_document("d-1", _OWNER)
        assert result == [
            {"id": "ch-1", "title": "Chapter 1", "act": "", "category": "Chapter", "index": 0, "pov": ""},
            {"id": "ch-2", "title": "Chapter 2", "act": "", "category": "Chapter", "index": 1, "pov": ""},
        ]

    def test_orders_by_relationship_index(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        chapter_repo.list_by_document("d-1", _OWNER)
        cypher, _ = extract_call(neo4j_session)
        assert "ORDER BY r.index" in cypher

    def test_returns_empty_list_when_no_chapters(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        result = chapter_repo.list_by_document("d-1", _OWNER)
        assert result == []

    def test_passes_document_id(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        chapter_repo.list_by_document("d-999", _OWNER)
        _, params = extract_call(neo4j_session)
        assert params["document_id"] == "d-999"

    def test_returns_act(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "ch-1", "title": "Chapter 1", "act": "Act I", "category": "Chapter", "index": 0, "pov": ""},
            {"id": "ch-2", "title": "Chapter 2", "act": "Act II", "category": "Chapter", "index": 1, "pov": ""},
        ]
        result = chapter_repo.list_by_document("d-1", _OWNER)
        assert result == [
            {"id": "ch-1", "title": "Chapter 1", "act": "Act I", "category": "Chapter", "index": 0, "pov": ""},
            {"id": "ch-2", "title": "Chapter 2", "act": "Act II", "category": "Chapter", "index": 1, "pov": ""},
        ]

    def test_returns_category(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "ch-1", "title": "Chapter 1", "act": "Act I", "category": "Chapter", "index": 0, "pov": ""},
            {"id": "ch-2", "title": "Dramatis", "act": "", "category": "Character", "index": 1, "pov": ""},
        ]
        result = chapter_repo.list_by_document("d-1", _OWNER)
        assert result == [
            {"id": "ch-1", "title": "Chapter 1", "act": "Act I", "category": "Chapter", "index": 0, "pov": ""},
            {"id": "ch-2", "title": "Dramatis", "act": "", "category": "Character", "index": 1, "pov": ""},
        ]

    def test_defaults_missing_act_to_empty(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "ch-1", "title": None, "act": None, "index": 0}]
        result = chapter_repo.list_by_document("d-1", _OWNER)
        assert result[0]["act"] == ""

    def test_defaults_missing_category_to_chapter(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "ch-1", "title": "C", "act": "", "index": 0}]
        result = chapter_repo.list_by_document("d-1", _OWNER)
        assert result[0]["category"] == "Chapter"

    def test_defaults_missing_title_to_empty(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "ch-1", "title": None, "index": 0}]
        result = chapter_repo.list_by_document("d-1", _OWNER)
        assert result[0]["title"] == ""


# ---------------------------------------------------------------------------
# load
# ---------------------------------------------------------------------------


class TestLoadChapter:  # pylint: disable=too-many-public-methods
    """Behaviour of ChapterRepository.load()."""

    def test_returns_none_when_not_found(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert chapter_repo.load("nonexistent", _OWNER) is None

    def test_returns_none_when_first_record_has_null_id(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"chapter_id": None}]
        assert chapter_repo.load("ch-1", _OWNER) is None

    def test_returns_chapter_with_paragraphs_and_sentences(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "chapter_id": "ch-1",
                "chapter_title": "Intro",
                "paragraph_id": "p-1",
                "paragraph_index": 0,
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
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert ch.id == "ch-1"
        assert ch.title == "Intro"
        assert len(ch.paragraphs) == 1
        assert ch.paragraphs[0].id == "p-1"
        assert len(ch.paragraphs[0].sentences) == 1
        assert ch.paragraphs[0].sentences[0].id == "s-1"
        assert len(ch.paragraphs[0].sentences[0].tokens) == 1
        assert ch.paragraphs[0].sentences[0].tokens[0].text == "Hello"
        assert ch.paragraphs[0].sentences[0].tokens[0].style is Style.ITALIC
        assert ch.paragraphs[0].sentences[0].tokens[0].family is Family.MONOSPACE
        assert ch.paragraphs[0].sentences[0].tokens[0].size == "2em"
        assert ch.paragraphs[0].sentences[0].tokens[0].decoration is Decoration.UNDERLINE
        cypher, _ = extract_call(neo4j_session)
        assert "t.decoration AS token_decoration" in cypher

    def test_load_carries_sentence_dialogue_attrs(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "chapter_id": "ch-1",
                "chapter_title": "Intro",
                "paragraph_id": "p-1",
                "paragraph_index": 0,
                "sentence_id": "s-1",
                "sentence_index": 0,
                "sentence_is_dialogue": True,
                "sentence_dialogue_start_token": 1,
                "sentence_dialogue_end_token": 3,
                "sentence_dialogue_checked_at": "2026-01-02T03:04:05+00:00",
                "sentence_dialogue_spans": [1, 3],
            }
        ]

        ch = chapter_repo.load("ch-1", _OWNER)

        assert ch is not None
        sentence = ch.paragraphs[0].sentences[0]
        assert sentence.is_dialogue is True
        assert sentence.dialogue_start_token == 1
        assert sentence.dialogue_end_token == 3
        assert sentence.dialogue_checked_at == "2026-01-02T03:04:05+00:00"
        assert sentence.dialogue_spans == [(1, 3)]

    def test_defaults_null_title_to_empty(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "chapter_id": "ch-1",
                "chapter_title": None,
                "paragraph_id": None,
                "paragraph_index": None,
                "sentence_id": None,
                "sentence_index": None,
                "token_id": None,
                "token_index": None,
                "token_text": None,
                "token_type": None,
                "token_trailing_ws": None,
                "token_pos": None,
                "token_lemma": None,
                "token_is_digit": None,
                "token_like_num": None,
                "token_is_alpha": None,
                "token_is_stop": None,
            }
        ]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert ch.title == ""
        assert len(ch.paragraphs) == 0

    def test_sets_state_to_sync(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"chapter_id": "ch-1", "chapter_title": "X"}]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch.state == DataState.SYNC

    def test_loads_act_from_graph(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "chapter_id": "ch-1",
                "chapter_title": "Intro",
                "chapter_act": "Act I",
                "chapter_category": "Chapter",
                "paragraph_id": None,
                "paragraph_index": None,
                "sentence_id": None,
                "sentence_index": None,
                "token_id": None,
                "token_index": None,
                "token_text": None,
                "token_type": None,
                "token_trailing_ws": None,
                "token_pos": None,
                "token_lemma": None,
                "token_is_digit": None,
                "token_like_num": None,
                "token_is_alpha": None,
                "token_is_stop": None,
            }
        ]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert ch.act == "Act I"

    def test_loads_paragraph_layout_from_graph(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "chapter_id": "ch-1",
                "chapter_title": "Intro",
                "chapter_act": "Act I",
                "chapter_category": "Chapter",
                "paragraph_id": "p-1",
                "paragraph_index": 0,
                "paragraph_layout_kind": "quoted",
                "paragraph_layout_variant": "reading",
                "sentence_id": None,
                "sentence_index": None,
                "token_id": None,
                "token_index": None,
                "token_text": None,
                "token_type": None,
                "token_trailing_ws": None,
                "token_pos": None,
                "token_lemma": None,
                "token_is_digit": None,
                "token_like_num": None,
                "token_is_alpha": None,
                "token_is_stop": None,
            }
        ]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert (ch.paragraphs[0].layout_kind, ch.paragraphs[0].layout_variant) == ("quoted", "reading")

    def test_loads_category_from_graph(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "chapter_id": "ch-1",
                "chapter_title": "Dramatis",
                "chapter_act": "",
                "chapter_category": "Character",
                "paragraph_id": None,
                "paragraph_index": None,
                "sentence_id": None,
                "sentence_index": None,
                "token_id": None,
                "token_index": None,
                "token_text": None,
                "token_type": None,
                "token_trailing_ws": None,
                "token_pos": None,
                "token_lemma": None,
                "token_is_digit": None,
                "token_like_num": None,
                "token_is_alpha": None,
                "token_is_stop": None,
            }
        ]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert ch.category == "Character"

    def test_list_carries_the_pov_character_title(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "c1", "title": "Opening 1", "act": "Act I", "category": "Chapter", "index": 0, "pov": "Karakas"},
            {"id": "k1", "title": "Karakas", "act": "", "category": "Character", "index": 1, "pov": None},
        ]

        rows = chapter_repo.list_by_document("d-1", _OWNER)

        assert rows[0]["pov"] == "Karakas"
        assert rows[1]["pov"] == ""
        cypher, _ = extract_call(neo4j_session)
        assert "pov:Chapter {id: c.pov}" in cypher

    def test_finds_a_chapter_id_by_title(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "c9"}]

        assert chapter_repo.find_id_by_title("d-1", "Opening 1", _OWNER) == "c9"

        cypher, params = extract_call(neo4j_session)
        assert "title_key: toLower($title)" in cypher
        assert params == {"document_id": "d-1", "title": "Opening 1", "owner": _OWNER}

    def test_chapter_id_by_title_is_none_when_absent(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert chapter_repo.find_id_by_title("d-1", "Ghost", _OWNER) is None

    def test_loads_the_pov_from_graph(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"chapter_id": "ch-1", "chapter_pov": "k1"}]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None and ch.pov == "k1"

    def test_finds_a_character_id_by_title(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "k1"}]

        assert chapter_repo.find_character_id_by_title("d-1", "Karakas", _OWNER) == "k1"

        cypher, params = extract_call(neo4j_session)
        assert "category: 'Character'" in cypher
        assert "title_key: toLower($title)" in cypher
        assert params == {"document_id": "d-1", "title": "Karakas", "owner": _OWNER}

    def test_character_id_by_title_is_none_when_absent(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert chapter_repo.find_character_id_by_title("d-1", "Ghost", _OWNER) is None

    def test_finds_a_character_title_by_id(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"title": "Karakas"}]

        assert chapter_repo.find_character_title("d-1", "k1", _OWNER) == "Karakas"

        cypher, params = extract_call(neo4j_session)
        assert "category: 'Character'" in cypher
        assert params == {"document_id": "d-1", "pov_id": "k1", "owner": _OWNER}

    def test_character_title_by_id_is_none_when_dangling(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert chapter_repo.find_character_title("d-1", "ghost", _OWNER) is None

    @staticmethod
    def _character(character_id: str, title: str, **names: Any) -> dict[str, Any]:
        return {
            "id": character_id,
            "title": title,
            "first_name": names.get("first_name", ""),
            "surname": names.get("surname", ""),
            "middle_names": names.get("middle_names", []),
            "nicknames": names.get("nicknames", []),
            "gender": None,
        }

    def test_finds_a_character_by_name_with_nickname_first_precedence(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            self._character("k2", "Kiral Other", first_name="Kiral", surname="Other"),
            self._character("k1", "Karakas", first_name="Edgar", surname="Karakas", nicknames=["Kiral"]),
        ]

        found = chapter_repo.find_character_by_name("d-1", ["kiral"], _OWNER)

        assert found == {"id": "k1", "title": "Karakas"}
        cypher, params = extract_call(neo4j_session)
        assert "category: 'Character'" in cypher
        assert params == {"document_id": "d-1", "owner": _OWNER}

    def test_prefers_a_first_name_to_a_surname_then_the_full_name(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            self._character("s", "Surname Jael", first_name="Ann", surname="Jael"),
            self._character("f", "First Jael", first_name="Jael", surname="Smith"),
        ]

        assert chapter_repo.find_character_by_name("d-1", ["jael"], _OWNER) == {"id": "f", "title": "First Jael"}

    def test_finds_a_character_by_the_full_name_with_middle_names(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            self._character("k1", "Karakas", first_name="Kiral", middle_names=["Edgar"], surname="Karakas"),
        ]

        found = chapter_repo.find_character_by_name("d-1", ["kiral", "edgar", "karakas"], _OWNER)

        assert found == {"id": "k1", "title": "Karakas"}

    def test_takes_the_earlier_character_when_two_match_alike(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            self._character("a", "Tobi A", first_name="Tobi"),
            self._character("b", "Tobi B", first_name="Tobi"),
        ]

        assert chapter_repo.find_character_by_name("d-1", ["tobi"], _OWNER) == {"id": "a", "title": "Tobi A"}

    def test_matches_a_name_ignoring_accents_on_either_side_and_hyphens(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            self._character("j", "Jón", first_name="Jón", surname="Ásgeirsson"),
            self._character("n", "Nunez", first_name="Mary-Jane", surname="Nunez"),
        ]

        assert chapter_repo.find_character_by_name("d-1", ["jon"], _OWNER) == {"id": "j", "title": "Jón"}
        assert chapter_repo.find_character_by_name("d-1", ["Jon", "Asgeirsson"], _OWNER) == {"id": "j", "title": "Jón"}
        assert chapter_repo.find_character_by_name("d-1", ["núñez"], _OWNER) == {"id": "n", "title": "Nunez"}
        assert chapter_repo.find_character_by_name("d-1", ["mary", "jane"], _OWNER) == {"id": "n", "title": "Nunez"}

    def test_character_by_name_is_none_when_nothing_matches(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [self._character("k1", "Karakas", first_name="Kiral")]
        assert chapter_repo.find_character_by_name("d-1", ["ghost"], _OWNER) is None
        assert chapter_repo.find_character_by_name("d-1", ["kir"], _OWNER) is None

    def test_suggests_characters_whose_names_contain_the_typed_text(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "k1", "title": "Karakas"}]

        suggestions = chapter_repo.find_characters_containing("d-1", "kira", _OWNER)

        assert suggestions == [{"id": "k1", "title": "Karakas"}]
        cypher, params = extract_call(neo4j_session)
        assert "CONTAINS $text" in cypher
        assert params["text"] == "kira"
        assert "category: 'Character'" in cypher

    def test_lists_every_character_name_part(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "first_name": "Kiral",
                "surname": "Karakas",
                "middle_names": ["Edgar"],
                "nicknames": ["Kira"],
            },
            {
                "first_name": "",
                "surname": "Karakas",
                "middle_names": [],
                "nicknames": ["K"],
            },
        ]

        names = chapter_repo.list_character_names("d-1", _OWNER)

        assert names == ["Edgar", "K", "Karakas", "Kira", "Kiral"]
        cypher, params = extract_call(neo4j_session)
        assert "category: 'Character'" in cypher
        assert params == {"document_id": "d-1", "owner": _OWNER}

    def test_character_names_are_empty_when_the_document_has_none(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []

        assert chapter_repo.list_character_names("d-1", _OWNER) == []

    def test_lists_every_character_with_their_names(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "id": "k1",
                "title": "Karakas",
                "first_name": "Kiral",
                "surname": "Karakas",
                "middle_names": ["Edgar"],
                "nicknames": ["Kira"],
                "gender": "male",
            },
            {
                "id": "k2",
                "title": "Jael",
                "first_name": "",
                "surname": "Adams",
                "middle_names": [],
                "nicknames": [],
                "gender": None,
            },
        ]

        characters = chapter_repo.list_characters("d-1", _OWNER)

        assert [character.id for character in characters] == ["k1", "k2"]
        assert characters[0].title == "Karakas"
        assert characters[0].first_name == "Kiral"
        assert characters[0].surname == "Karakas"
        assert characters[0].middle_names == ["Edgar"]
        assert characters[0].nicknames == ["Kira"]
        assert characters[0].gender == "male"
        assert characters[1].gender is None
        assert all(character.category == "Character" for character in characters)
        cypher, params = extract_call(neo4j_session)
        assert "category: 'Character'" in cypher
        assert params == {"document_id": "d-1", "owner": _OWNER}

    def test_character_descriptions_take_the_role_and_occupation_paragraphs(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "k1", "text": "Role in Story: Police mate of Tobi’s"},
            {"id": "k1", "text": "OCCUPATION :  Police Sergeant "},
            {"id": "k1", "text": "Role in Story: a second role line"},
            {"id": "k2", "text": "Occupation:"},
            {"id": "k2", "text": "Roles everywhere: not a label"},
        ]

        descriptions = chapter_repo.character_descriptions("d-1", _OWNER)

        assert descriptions == {"k1": {"role": "Police mate of Tobi’s", "occupation": "Police Sergeant"}}
        _cypher, params = extract_call(neo4j_session)
        assert params == {"document_id": "d-1", "owner": _OWNER}

    def test_characters_are_empty_when_the_document_has_none(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []

        assert chapter_repo.list_characters("d-1", _OWNER) == []

    def test_loads_character_properties_from_graph(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "chapter_id": "ch-1",
                "chapter_title": "Karakas",
                "chapter_act": "",
                "chapter_category": "Character",
                "chapter_first_name": "Kiral",
                "chapter_surname": "Karakas",
                "chapter_middle_names": ["Edgar", "John"],
                "chapter_nicknames": ["Adams", "Jer"],
                "chapter_age": 34,
                "chapter_location": "York",
                "chapter_gender": "male",
                "chapter_pov": None,
                "paragraph_id": None,
                "paragraph_index": None,
                "paragraph_layout_kind": None,
                "paragraph_layout_variant": None,
                "sentence_id": None,
                "sentence_index": None,
                "token_id": None,
                "token_index": None,
                "token_text": None,
                "token_type": None,
                "token_trailing_ws": None,
                "token_pos": None,
                "token_lemma": None,
                "token_is_digit": None,
                "token_like_num": None,
                "token_is_alpha": None,
                "token_is_stop": None,
            }
        ]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert ch.first_name == "Kiral"
        assert ch.surname == "Karakas"
        assert ch.middle_names == ["Edgar", "John"]
        assert ch.nicknames == ["Adams", "Jer"]
        assert ch.age == 34
        assert ch.location == "York"
        assert ch.gender == "male"

    def test_defaults_null_category_to_chapter(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"chapter_id": "ch-1", "chapter_act": None}]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert ch.category == "Chapter"

    def test_defaults_null_act_to_empty(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"chapter_id": "ch-1", "chapter_act": None}]
        ch = chapter_repo.load("ch-1", _OWNER)
        assert ch is not None
        assert ch.act == ""


class TestFindDocumentId:
    """Behaviour of ChapterRepository.find_document_id()."""

    def test_returns_parent_document_id(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"document_id": "d-1"}]
        assert chapter_repo.find_document_id("ch-1", _OWNER) == "d-1"

    def test_calls_reverse_part_of_cypher(self, chapter_repo, neo4j_session):
        chapter_repo.find_document_id("ch-1", _OWNER)
        cypher, params = extract_call(neo4j_session)
        assert "-[:PART_OF]->" in cypher
        assert params == {"chapter_id": "ch-1", "owner": _OWNER}

    def test_returns_none_when_orphan(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert chapter_repo.find_document_id("ch-1", _OWNER) is None

    def test_returns_none_when_null_id(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"document_id": None}]
        assert chapter_repo.find_document_id("ch-1", _OWNER) is None


class TestFindNarrativeContext:
    """Behaviour of ChapterRepository.find_narrative_context()."""

    def test_answers_the_perspective_and_the_pov_character(self, chapter_repo, neo4j_session):
        character = {"title": "Karakas", "first_name": "Edgar", "surname": "Karakas", "nicknames": ["Ed"], "gender": "male"}
        neo4j_session.run.return_value = [
            {
                "document_id": "d1",
                "narrative_perspective": "first_person",
                "pov_character_id": "k1",
                "pov_character": character,
                "nightly_pov_analysis": True,
                "pov_suggestions": True,
            }
        ]

        assert chapter_repo.find_narrative_context("ch-1", _OWNER) == {
            "document_id": "d1",
            "narrative_perspective": "first_person",
            "pov_character_id": "k1",
            "pov_character": character,
            "nightly_pov_analysis": True,
            "pov_suggestions": True,
        }

        cypher, params = extract_call(neo4j_session)
        assert "(d:Document {owner: $owner})" in cypher
        assert "category: 'Character'" in cypher
        assert "d.id AS document_id" in cypher
        assert params == {"chapter_id": "ch-1", "owner": _OWNER}

    def test_an_unset_perspective_and_pov_read_as_empty(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"document_id": "d1", "narrative_perspective": None, "pov_character_id": None, "pov_character": None}
        ]

        assert chapter_repo.find_narrative_context("ch-1", _OWNER) == {
            "document_id": "d1",
            "narrative_perspective": "",
            "pov_character_id": None,
            "pov_character": None,
            "nightly_pov_analysis": False,
            "pov_suggestions": False,
        }

    def test_is_none_for_a_chapter_the_account_does_not_own(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []

        assert chapter_repo.find_narrative_context("ch-1", "mallory") is None


@pytest.mark.parametrize(
    ("records", "expected"), [([{"dialogue_quotes": "single"}], "single"), ([{"dialogue_quotes": None}], "double"), ([], "double")]
)
def test_the_dialogue_quotes_are_those_the_chapters_document_uses(chapter_repo, neo4j_session, records, expected):
    neo4j_session.run.return_value = records

    assert chapter_repo.find_dialogue_quotes("ch-1", _OWNER) == expected

    cypher, params = extract_call(neo4j_session)
    assert "(c:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})" in cypher
    assert params == {"chapter_id": "ch-1", "owner": _OWNER}


# ---------------------------------------------------------------------------
# reorder
# ---------------------------------------------------------------------------


class TestReorder:
    """Behaviour of ChapterRepository.reorder()."""

    def test_rewrites_indices_from_ordered_ids(self, chapter_repo, neo4j_session):
        chapter_repo.reorder("d-1", owner=_OWNER, ordered_ids=["ch-1", "ch-2", "ch-3"])

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document" in cypher
        assert "<-[r:PART_OF]-(c:Chapter" in cypher
        assert "SET r.index = entry.index" in cypher
        assert params["document_id"] == "d-1"
        assert params["entries"] == [
            {"id": "ch-1", "index": 0},
            {"id": "ch-2", "index": 1},
            {"id": "ch-3", "index": 2},
        ]

    def test_renumbers_a_single_chapter(self, chapter_repo, neo4j_session):
        chapter_repo.reorder("d-1", owner=_OWNER, ordered_ids=["ch-9"])

        _, params = extract_call(neo4j_session)
        assert params["entries"] == [{"id": "ch-9", "index": 0}]


# ---------------------------------------------------------------------------
# retitle
# ---------------------------------------------------------------------------


class TestRetitle:
    """Behaviour of ChapterRepository.retitle()."""

    def test_rewrites_titles_from_entries(self, chapter_repo, neo4j_session):
        chapter_repo.retitle("d-1", owner=_OWNER, entries=[{"id": "ch-1", "title": "Opening 1"}])

        tx = neo4j_session.begin_transaction.return_value.__enter__.return_value
        clear_cypher, clear_params = tx.run.call_args_list[0].args
        assert "MATCH (d:Document" in clear_cypher
        assert "<-[r:PART_OF]-(c:Chapter" in clear_cypher
        assert "SET c.title_key = c.id" in clear_cypher
        assert clear_params["document_id"] == "d-1"
        assert clear_params["owner"] == _OWNER
        assert clear_params["entries"] == [{"id": "ch-1", "title": "Opening 1"}]

    def test_sets_the_final_titles_after_clearing(self, chapter_repo, neo4j_session):
        entries = [{"id": "ch-1", "title": "Opening 1"}, {"id": "ch-2", "title": "Setup 2"}]
        chapter_repo.retitle("d-1", owner=_OWNER, entries=entries)

        tx = neo4j_session.begin_transaction.return_value.__enter__.return_value
        final_cypher, final_params = tx.run.call_args_list[1].args
        assert "SET c.title = entry.title" in final_cypher
        assert "c.title_key = toLower(entry.title)" in final_cypher
        assert final_params["document_id"] == "d-1"
        assert final_params["entries"] == entries

    def test_a_deadlocked_retitle_runs_both_statements_again(self, chapter_repo, neo4j_session):
        tx = neo4j_session.begin_transaction.return_value.__enter__.return_value
        neo4j_session.begin_transaction.return_value.__exit__.return_value = False
        tx.run.side_effect = [None, TransientError("deadlock"), None, None]
        chapter_repo.retitle("d-1", owner=_OWNER, entries=[{"id": "ch-1", "title": "Opening 1"}])
        assert neo4j_session.begin_transaction.call_count == 2
        assert tx.run.call_args_list[2].args == tx.run.call_args_list[0].args

    def test_clearing_and_finals_share_one_transaction(self, chapter_repo, neo4j_session):
        chapter_repo.retitle("d-1", owner=_OWNER, entries=[{"id": "ch-1", "title": "Opening 1"}])

        neo4j_session.begin_transaction.assert_called_once_with(metadata={"owner": _OWNER})
        tx = neo4j_session.begin_transaction.return_value.__enter__.return_value
        assert tx.run.call_count == 2


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


class TestOwnershipScoping:
    """Every chapter query is scoped to the account that owns its document.

    A chapter is reached only through its document, so each query either matches the
    document on ``owner`` or joins to it. Without that, any caller naming any chapter
    id would be handed another account's text — and a write would attach itself to a
    document belonging to someone else.
    """

    def test_new_matches_the_document_owner(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.NEW

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(d:Document {id: $document_id, owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_changed_matches_the_document_owner(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.CHANGED

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "(d:Document {id: $document_id, owner: $owner})" in cypher

    def test_delete_joins_to_the_owning_document(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.DELETED

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_load_joins_to_the_owning_document(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []

        chapter_repo.load("ch-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_list_by_document_matches_the_document_owner(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []

        chapter_repo.list_by_document("d-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(d:Document {id: $document_id, owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_find_document_id_matches_the_document_owner(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []

        chapter_repo.find_document_id("ch-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(d:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_reorder_matches_the_document_owner(self, chapter_repo, neo4j_session):
        chapter_repo.reorder("d-1", ["ch-1"], owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(d:Document {id: $document_id, owner: $owner})" in cypher
        assert params["owner"] == _OWNER


class TestSceneBreaks:
    """A chapter's scene breaks are written after its paragraphs and read back with it."""

    def _chapter_with_a_break(self, chapter, state: DataState):
        chapter.state = state
        chapter.paragraphs.append(Paragraph(id="p-1"))
        chapter.paragraphs.append(Paragraph(id="p-2"))
        chapter.scene_breaks = [SceneBreak(id="s-1", before_paragraph_id="p-2")]
        return chapter

    @pytest.mark.parametrize("state", [DataState.NEW, DataState.CHANGED])
    def test_a_saved_chapter_writes_its_breaks_after_its_paragraphs(self, chapter_repo, neo4j_session, chapter, state):
        chapter_repo.save(self._chapter_with_a_break(chapter, state), document_id="d1", owner=_OWNER)

        assert neo4j_session.run.call_count == 2
        cypher, params = extract_call(neo4j_session, 1)
        assert "MERGE (sb:SceneBreak {id: b.id})" in cypher
        assert "MERGE (sb)-[:PRECEDES]->(p)" in cypher
        assert params["scene_breaks"] == [{"id": "s-1", "before": "p-2"}]
        assert (params["chapter_id"], params["owner"]) == (chapter.id, _OWNER)

    def test_breaks_the_chapter_no_longer_has_are_deleted(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.CHANGED

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session, 1)
        assert "DETACH DELETE gone" in cypher
        assert params["scene_breaks"] == []

    def test_an_unchanged_chapter_writes_nothing(self, chapter_repo, neo4j_session, chapter):
        chapter_repo.save(self._chapter_with_a_break(chapter, DataState.SYNC), document_id="d1", owner=_OWNER)

        neo4j_session.run.assert_not_called()

    def test_a_deleted_chapter_takes_its_breaks_with_it(self, chapter_repo, neo4j_session, chapter):
        chapter.state = DataState.DELETED

        chapter_repo.save(chapter, document_id="d1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "(sb:SceneBreak)-[:PART_OF]->(c)" in cypher
        assert neo4j_session.run.call_count == 1

    def test_load_reads_the_breaks(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"chapter_id": "ch-1", "paragraph_id": "p-1", "paragraph_index": 0, "chapter_scene_breaks": [["s-1", "p-2"]]},
            {"chapter_id": "ch-1", "paragraph_id": "p-2", "paragraph_index": 1, "chapter_scene_breaks": [["s-1", "p-2"]]},
        ]

        loaded = chapter_repo.load("ch-1", _OWNER)

        assert loaded is not None
        assert loaded.scene_breaks == [SceneBreak(id="s-1", before_paragraph_id="p-2")]
        cypher, _ = extract_call(neo4j_session)
        assert "(sb)-[:PRECEDES]->(before:Paragraph)-[:PART_OF]->(c)" in cypher
