"""Tests for SentenceRepository."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from dockb.models.base import DataState
from dockb.models.formatting import Decoration, Family, Style, Weight
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token, Type

_OWNER = "acct-1"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def extract_call(mock_session: MagicMock, call_index: int = 0) -> tuple[str, dict[str, Any]]:
    """Return (cypher, params_dict) from the *call_index*-th session.run() call."""
    call = mock_session.run.call_args_list[call_index]
    cypher: str = call.args[0]
    # Params may be a second positional arg or spread as kwargs
    if len(call.args) > 1:
        params: dict[str, Any] = call.args[1]
    else:
        params = call.kwargs
    return cypher, params


# ---------------------------------------------------------------------------
# Token-level param assertions (shared by NEW and CHANGED tests)
# ---------------------------------------------------------------------------

TOKEN_A_DICT = {
    "text": "Hello",
    "trailing_ws": "",
    "type": "word",
    "pos": "PROPN",
    "lemma": "hello",
    "dep": "nsubj",
    "is_alpha": True,
    "is_digit": False,
    "like_num": False,
    "is_stop": False,
}

TOKEN_B_DICT = {
    "text": "world",
    "trailing_ws": "",
    "type": "word",
    "pos": "NOUN",
    "lemma": "world",
    "dep": "obj",
    "is_alpha": True,
    "is_digit": False,
    "like_num": False,
    "is_stop": False,
}


def assert_token_dict(actual: dict[str, Any], expected: dict[str, Any], index: int) -> None:
    for key, val in expected.items():
        assert actual[key] == val, f"token[{index}].{key}"
    assert actual.get("index") == index, f"token[{index}].index"


def make_token(text: str, type_: Type = Type.WORD, **kw: Any) -> Token:
    """Build a Token with sensible defaults for repo tests."""
    return Token(text=text, type=type_, **kw)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSaveNewSentence:
    """Behaviour when sentence.state == DataState.NEW."""

    def test_merges_sentence_node_and_unwinds_tokens(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        sentence.tokens.append(make_token("Hello"))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "MATCH (p:Paragraph" in cypher
        assert "MERGE (s:Sentence" in cypher
        assert "UNWIND $tokens" in cypher
        assert "MERGE (tok:Token" in cypher
        assert "ON CREATE SET" in cypher
        assert "ON MATCH SET" in cypher
        assert "MERGE (tok)-[r:PART_OF]->(s)" in cypher or "CREATE (tok)-[:PART_OF]->(s)" in cypher

    def test_passes_paragraph_and_sentence_ids(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["paragraph_id"] == "p1"
        assert params["sentence_id"] == sentence.id

    def test_passes_token_params(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        sentence.tokens.append(make_token("Hello", pos=POS.PROPN, lemma="hello", dep="nsubj", is_alpha=True))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        tokens = params["tokens"]
        assert len(tokens) == 1
        assert_token_dict(tokens[0], TOKEN_A_DICT, index=0)

    def test_writes_dependency_label_in_cypher(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        sentence.tokens.append(make_token("Mary", pos=POS.PROPN, dep="nsubj", is_alpha=True))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "tok.dep = t.dep" in cypher

    def test_passes_token_formatting_params(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        sentence.tokens.append(
            make_token(
                "Hello", style=Style.ITALIC, weight=Weight.BOLD, family=Family.MONOSPACE, size="2em", decoration=Decoration.UNDERLINE
            )
        )

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        token = params["tokens"][0]
        assert token["style"] == "italic"
        assert token["weight"] == "bold"
        assert token["family"] == "monospace"
        assert token["size"] == "2em"
        assert token["decoration"] == "underline"

    def test_preserves_token_order(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        sentence.tokens.append(make_token("Hello", pos=POS.PROPN, lemma="hello", dep="nsubj", is_alpha=True))
        sentence.tokens.append(make_token("world", pos=POS.NOUN, lemma="world", dep="obj", is_alpha=True))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        tokens = params["tokens"]
        assert len(tokens) == 2
        assert_token_dict(tokens[0], TOKEN_A_DICT, index=0)
        assert_token_dict(tokens[1], TOKEN_B_DICT, index=1)

    def test_does_not_include_orphan_cleanup(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        sentence.tokens.append(make_token("Hello"))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" not in cypher or "DETACH DELETE" not in cypher


class TestSaveChangedSentence:
    """Behaviour when sentence.state == DataState.CHANGED."""

    def test_includes_orphan_cleanup(self, repo, neo4j_session, sentence):
        sentence.state = DataState.CHANGED
        sentence.tokens.append(make_token("Hello"))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" in cypher
        assert "DETACH DELETE orphan" in cypher

    def test_passes_only_current_tokens_after_removal(self, repo, neo4j_session, sentence):
        sentence.state = DataState.CHANGED
        token_a = make_token("Hello", pos=POS.PROPN, lemma="hello", dep="nsubj", is_alpha=True)
        token_b = make_token("world", pos=POS.NOUN, lemma="world", dep="obj", is_alpha=True)
        sentence.tokens.append(token_a)
        sentence.tokens.append(token_b)
        sentence.delete_child(token_a.id)

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        _, params = extract_call(neo4j_session)
        tokens = params["tokens"]
        assert len(tokens) == 1
        assert_token_dict(tokens[0], TOKEN_B_DICT, index=0)


class TestSaveDeletedSentence:  # pylint: disable=too-few-public-methods
    """Behaviour when sentence.state == DataState.DELETED."""

    def test_detach_deletes_the_sentence(self, repo, neo4j_session, sentence):
        sentence.state = DataState.DELETED
        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "DETACH DELETE" in cypher
        assert params["sentence_id"] == sentence.id


class TestSaveSkipStates:  # pylint: disable=too-few-public-methods
    """States that should NOT call session.run()."""

    @pytest.mark.parametrize("state", [DataState.SYNC, DataState._])
    def test_skips_run(self, state, repo, neo4j_session, sentence):
        sentence.state = state
        repo.save(sentence, paragraph_id="p1", owner=_OWNER)
        neo4j_session.run.assert_not_called()


class TestSaveDirtySentence:  # pylint: disable=too-few-public-methods
    """Dirty flag guard."""

    def test_raises_value_error(self, repo, neo4j_session, sentence):
        sentence.dirty = True
        sentence.state = DataState.CHANGED
        with pytest.raises(ValueError, match="(?i)dirty"):
            repo.save(sentence, paragraph_id="p1", owner=_OWNER)
        neo4j_session.run.assert_not_called()


class TestSaveMany:
    """save_many() — one UNWIND query per data state."""

    def test_batches_new_sentences_into_one_run(self, repo, neo4j_session):
        s1 = Sentence(id="s1", state=DataState.NEW, text="Hello")
        s2 = Sentence(id="s2", state=DataState.NEW, text="World")
        s1.tokens.append(make_token("Hello"))

        repo.save_many(
            [
                (s1, {"paragraph_id": "p1", "owner": _OWNER}),
                (s2, {"paragraph_id": "p2", "owner": _OWNER}),
            ]
        )

        assert neo4j_session.run.call_count == 1
        cypher, params = extract_call(neo4j_session)
        assert "UNWIND $rows AS row" in cypher
        rows = params["rows"]
        assert [r["sentence_id"] for r in rows] == ["s1", "s2"]
        assert rows[0]["paragraph_id"] == "p1"
        assert rows[0]["tokens"]

    def test_changed_batch_includes_orphan_cleanup(self, repo, neo4j_session):
        s = Sentence(id="s1", state=DataState.CHANGED, text="Hello")
        s.tokens.append(make_token("Hello"))

        repo.save_many([(s, {"paragraph_id": "p1", "owner": _OWNER})])

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" in cypher
        assert "DETACH DELETE orphan" in cypher

    def test_deleted_batch_detaches_each_sentence(self, repo, neo4j_session):
        s1 = Sentence(id="s1", state=DataState.DELETED)
        s2 = Sentence(id="s2", state=DataState.DELETED)

        repo.save_many(
            [
                (s1, {"paragraph_id": "p1", "owner": _OWNER}),
                (s2, {"paragraph_id": "p2", "owner": _OWNER}),
            ]
        )

        cypher, params = extract_call(neo4j_session)
        assert "DETACH DELETE" in cypher
        assert [r["sentence_id"] for r in params["rows"]] == ["s1", "s2"]

    def test_separates_states_into_separate_runs(self, repo, neo4j_session):
        new = Sentence(id="s1", state=DataState.NEW, text="Hello")
        changed = Sentence(id="s2", state=DataState.CHANGED, text="World")

        repo.save_many(
            [
                (new, {"paragraph_id": "p1", "owner": _OWNER}),
                (changed, {"paragraph_id": "p2", "owner": _OWNER}),
            ]
        )

        assert neo4j_session.run.call_count == 2

    def test_raises_on_dirty_entry_without_running(self, repo, neo4j_session):
        dirty = Sentence(id="s1", state=DataState.NEW, text="Hello")
        dirty.dirty = True
        with pytest.raises(ValueError, match="(?i)dirty"):
            repo.save_many([(dirty, {"paragraph_id": "p1", "owner": _OWNER})])
        neo4j_session.run.assert_not_called()

    def test_skips_sync_entries(self, repo, neo4j_session):
        s = Sentence(id="s1", state=DataState.SYNC, text="Hello")
        repo.save_many([(s, {"paragraph_id": "p1", "owner": _OWNER})])
        neo4j_session.run.assert_not_called()


# ---------------------------------------------------------------------------
# list_by_paragraph
# ---------------------------------------------------------------------------


class TestListByParagraph:
    """Behaviour of SentenceRepository.list_by_paragraph()."""

    def test_returns_ids(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "s-1"}, {"id": "s-2"}]
        result = repo.list_by_paragraph("p-1", _OWNER)
        assert result == [{"id": "s-1"}, {"id": "s-2"}]

    def test_returns_empty_list_when_no_sentences(self, repo, neo4j_session):
        neo4j_session.run.return_value = []
        result = repo.list_by_paragraph("p-1", _OWNER)
        assert result == []

    def test_passes_paragraph_id(self, repo, neo4j_session):
        neo4j_session.run.return_value = []
        repo.list_by_paragraph("p-999", _OWNER)
        _, params = extract_call(neo4j_session)
        assert params["paragraph_id"] == "p-999"


# ---------------------------------------------------------------------------
# load
# ---------------------------------------------------------------------------


class TestLoadSentence:
    """Behaviour of SentenceRepository.load()."""

    def test_returns_none_when_not_found(self, repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert repo.load("nonexistent", _OWNER) is None

    def test_returns_none_when_first_record_has_null_id(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"sentence_id": None}]
        assert repo.load("s-1", _OWNER) is None

    def test_returns_sentence_with_tokens(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "sentence_id": "s-1",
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
                "token_weight": "bold",
                "token_family": "monospace",
                "token_size": "2em",
                "token_decoration": "underline",
            }
        ]
        s = repo.load("s-1", _OWNER)
        assert s is not None
        assert s.id == "s-1"
        assert len(s.tokens) == 1
        assert s.tokens[0].text == "Hello"
        assert s.tokens[0].type == Type.WORD
        assert s.tokens[0].style is Style.ITALIC
        assert s.tokens[0].weight is Weight.BOLD
        assert s.tokens[0].family is Family.MONOSPACE
        assert s.tokens[0].size == "2em"
        assert s.tokens[0].decoration is Decoration.UNDERLINE

    def test_reads_a_token_stored_with_an_underline_style_as_underlined(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "sentence_id": "s-1",
                "token_id": "t-1",
                "token_index": 0,
                "token_text": "Hi",
                "token_type": "word",
                "token_style": "underline",
            }
        ]
        s = repo.load("s-1", _OWNER)
        assert s is not None
        assert s.tokens[0].style is Style._
        assert s.tokens[0].decoration is Decoration.UNDERLINE

    def test_writes_and_reads_the_decoration_in_cypher(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW
        sentence.tokens.append(make_token("Hi"))
        repo.save(sentence, paragraph_id="p1", owner=_OWNER)
        cypher, _ = extract_call(neo4j_session)
        assert "tok.decoration = t.decoration" in cypher

    def test_loads_dialogue_attrs(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "sentence_id": "s-1",
                "sentence_is_dialogue": True,
                "sentence_dialogue_start_token": 2,
                "sentence_dialogue_end_token": 6,
                "sentence_dialogue_checked_at": "2026-01-02T03:04:05+00:00",
                "sentence_dialogue_spans": [2, 6, 9, 12],
            }
        ]

        s = repo.load("s-1", _OWNER)

        assert s is not None
        assert s.is_dialogue is True
        assert s.dialogue_start_token == 2
        assert s.dialogue_end_token == 6
        assert s.dialogue_checked_at == "2026-01-02T03:04:05+00:00"
        assert s.dialogue_spans == [(2, 6), (9, 12)]

    def test_loads_dependency_label(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "sentence_id": "s-1",
                "token_id": "t-1",
                "token_index": 0,
                "token_text": "Mary",
                "token_type": "word",
                "token_trailing_ws": " ",
                "token_pos": "PROPN",
                "token_lemma": "Mary",
                "token_dep": "nsubj",
                "token_is_digit": False,
                "token_like_num": False,
                "token_is_alpha": True,
                "token_is_stop": False,
            }
        ]

        s = repo.load("s-1", _OWNER)

        assert s is not None
        assert s.tokens[0].dep == "nsubj"

    def test_load_defaults_missing_dependency_label_to_empty(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "sentence_id": "s-1",
                "token_id": "t-1",
                "token_index": 0,
                "token_text": "Mary",
                "token_type": "word",
                "token_trailing_ws": " ",
                "token_pos": "PROPN",
                "token_lemma": "Mary",
                "token_is_digit": False,
                "token_like_num": False,
                "token_is_alpha": True,
                "token_is_stop": False,
            }
        ]

        s = repo.load("s-1", _OWNER)

        assert s is not None
        assert s.tokens[0].dep == ""

    def test_load_defaults_missing_dialogue_attrs(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"sentence_id": "s-1"}]

        s = repo.load("s-1", _OWNER)

        assert s is not None
        assert not s.is_dialogue
        assert s.dialogue_start_token == -1
        assert s.dialogue_end_token == -1
        assert s.dialogue_checked_at == ""
        assert s.dialogue_spans == []

    def test_sets_state_to_sync(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"sentence_id": "s-1"}]
        s = repo.load("s-1", _OWNER)
        assert s.state == DataState.SYNC

    def test_missing_token_formatting_defaults_to_unset(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "sentence_id": "s-1",
                "token_id": "t-1",
                "token_index": 0,
                "token_text": "Hello",
                "token_type": "word",
                "token_trailing_ws": "",
                "token_pos": "NOUN",
                "token_lemma": "hello",
                "token_is_digit": False,
                "token_like_num": False,
                "token_is_alpha": True,
                "token_is_stop": False,
            }
        ]

        s = repo.load("s-1", _OWNER)

        assert s is not None
        assert s.tokens[0].style is Style._
        assert s.tokens[0].weight is Weight._
        assert s.tokens[0].family is Family._
        assert s.tokens[0].size == ""


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


class TestOwnershipScoping:
    """A sentence is reached only through its paragraph's document, so every query
    carries the owner: without it, any caller naming any sentence id would be handed
    another account's tokens."""

    def test_new_matches_the_paragraph_through_an_owned_document(self, repo, neo4j_session, sentence):
        sentence.state = DataState.NEW

        repo.save(sentence, paragraph_id="p-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER

    def test_delete_joins_to_the_owning_document(self, repo, neo4j_session, sentence):
        sentence.state = DataState.DELETED

        repo.save(sentence, paragraph_id="p-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert (
            "MATCH (s:Sentence {id: $sentence_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)"
            "-[:PART_OF]->(:Document {owner: $owner})" in cypher
        )
        assert params["owner"] == _OWNER

    def test_changed_sentence_invalidates_dialogue_state(self, repo, neo4j_session, sentence):
        sentence.state = DataState.CHANGED
        sentence.tokens.append(make_token("Hello"))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "SPOKEN_BY" not in cypher
        assert "s.dialogue_checked_at = null" in cypher

    def test_changed_sentence_drops_its_tokens_name_links(self, repo, neo4j_session, sentence):
        sentence.state = DataState.CHANGED
        sentence.tokens.append(make_token("Hello"))

        repo.save(sentence, paragraph_id="p1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "(s)<-[:PART_OF]-(:Token)-[names:NAMES|REFERS_TO]->()" in cypher
        assert "DELETE names" in cypher

    def test_a_changed_batch_drops_its_tokens_name_links(self, repo, neo4j_session):
        changed = Sentence(id="s1", state=DataState.CHANGED, text="Hello")
        changed.tokens.append(make_token("Hello"))

        repo.save_many([(changed, {"paragraph_id": "p1", "owner": _OWNER})])

        cypher, _ = extract_call(neo4j_session)
        assert "DELETE names" in cypher

    def test_load_joins_to_the_owning_document(self, repo, neo4j_session):
        neo4j_session.run.return_value = []

        repo.load("s-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert (
            "MATCH (s:Sentence {id: $sentence_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)"
            "-[:PART_OF]->(:Document {owner: $owner})" in cypher
        )
        assert params["owner"] == _OWNER

    def test_list_by_paragraph_matches_the_paragraph_through_an_owned_document(self, repo, neo4j_session):
        neo4j_session.run.return_value = []

        repo.list_by_paragraph("p-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert params["owner"] == _OWNER


class TestOwnsParagraph:
    """``owns_paragraph`` answers whether the caller may write beneath this paragraph.

    This is the question the create path asks before writing, because the write itself
    cannot report its own failure.
    """

    def test_true_when_the_paragraph_hangs_under_an_owned_document(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"owned": 1}]

        assert repo.owns_paragraph("p-1", _OWNER) is True

        cypher, params = extract_call(neo4j_session)
        assert "(n:Paragraph {id: $id})" in cypher
        assert "(d:Document {owner: $owner})" in cypher
        assert params == {"id": "p-1", "owner": _OWNER}

    def test_false_when_no_such_paragraph_is_owned(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"owned": 0}]

        assert repo.owns_paragraph("p-1", _OWNER) is False


class TestStampDialogue:
    """Behaviour of SentenceRepository.stamp_dialogue()."""

    def test_writes_sentence_attrs_and_token_fixes(self, repo, neo4j_session):
        stamps = [
            {
                "sentence_id": "s-1",
                "is_dialogue": True,
                "start_token": 2,
                "end_token": 6,
                "checked_at": "2026-01-02T03:04:05+00:00",
                "spans": [(2, 6), (9, 12)],
                "tokens": [{"id": "t-1", "text": "“", "trailing_ws": " "}],
            }
        ]

        repo.stamp_dialogue(stamps, owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "UNWIND $rows AS row" in cypher
        assert "s.is_dialogue = row.is_dialogue" in cypher
        assert "s.dialogue_spans = row.spans" in cypher
        assert "t.text = token.text" in cypher
        assert "t.trailing_ws = token.trailing_ws" in cypher
        assert params["rows"][0]["owner"] == _OWNER
        assert params["rows"][0]["sentence_id"] == "s-1"
        assert params["rows"][0]["spans"] == [2, 6, 9, 12]

    def test_scopes_writes_to_the_owning_document(self, repo, neo4j_session):
        repo.stamp_dialogue([{"sentence_id": "s-1", "tokens": []}], owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "(:Document {owner: row.owner})" in cypher


class TestResetDialogue:
    """Behaviour of SentenceRepository.reset_dialogue()."""

    def test_clears_the_dialogue_stamps_and_deletes_sentence_speakers(self, repo, neo4j_session):
        repo.reset_dialogue("c-1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "DELETE spoken" in cypher
        assert "SET s.dialogue_checked_at = null" in cypher

    def test_deletes_the_chapters_utterances(self, repo, neo4j_session):
        repo.reset_dialogue("c-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session, 1)
        assert (
            "MATCH (u:Utterance)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})"
            "-[:PART_OF]->(:Document {owner: $owner})" in cypher
        )
        assert "DETACH DELETE u" in cypher
        assert params == {"chapter_id": "c-1", "owner": _OWNER}

    def test_scopes_the_reset_to_one_chapter_of_the_owners_document(self, repo, neo4j_session):
        repo.reset_dialogue("c-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert (
            "MATCH (s:Sentence)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})"
            "-[:PART_OF]->(:Document {owner: $owner})" in cypher
        )
        assert params == {"chapter_id": "c-1", "owner": _OWNER}


def test_outdating_a_documents_dialogue_clears_its_stamps_and_deletes_nothing(repo, neo4j_session):
    repo.outdate_document_dialogue("d-1", owner=_OWNER)

    assert neo4j_session.run.call_count == 1
    cypher, params = extract_call(neo4j_session)
    assert "(:Chapter)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})" in cypher
    assert "SET s.dialogue_checked_at = null" in cypher
    assert "DELETE" not in cypher
    assert params == {"document_id": "d-1", "owner": _OWNER}


class TestWriteUtterances:
    """Behaviour of SentenceRepository.write_utterances()."""

    _ROW = {
        "id": "p-1:abc:1",
        "paragraph_id": "p-1",
        "ordinal": 1,
        "text": "Hello,",
        "text_hash": "abcd",
        "checked_at": "2026-12-02T00:00:00+00:00",
        "spans": [{"sentence_id": "s-1", "start_token": 1, "end_token": 2}],
        "speaker": {"character_id": "c-9", "method": "name", "confidence": 1.0, "reference": "Mary"},
    }

    def test_first_deletes_the_chapters_utterances_that_no_row_carries(self, repo, neo4j_session):
        repo.write_utterances("c-1", [self._ROW], owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert (
            "MATCH (u:Utterance)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})"
            "-[:PART_OF]->(:Document {owner: $owner})" in cypher
        )
        assert "WHERE NOT u.id IN $keep_ids" in cypher
        assert "DETACH DELETE u" in cypher
        assert params == {"chapter_id": "c-1", "owner": _OWNER, "keep_ids": ["p-1:abc:1"]}

    def test_then_merges_each_utterance_into_its_owned_paragraph(self, repo, neo4j_session):
        repo.write_utterances("c-1", [self._ROW], owner=_OWNER)

        cypher, params = extract_call(neo4j_session, 1)
        assert "UNWIND $rows AS row" in cypher
        assert "MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})" in cypher
        assert "MERGE (u:Utterance {id: row.id})" in cypher
        assert "MERGE (u)-[:PART_OF]->(p)" in cypher
        for field in ("paragraph_id", "ordinal", "text", "text_hash", "checked_at"):
            assert f"u.{field} = row.{field}" in cypher
        assert params["rows"] == [{**self._ROW, "owner": _OWNER}]

    def test_replaces_spans_and_only_the_deterministic_speaker(self, repo, neo4j_session):
        repo.write_utterances("c-1", [self._ROW], owner=_OWNER)

        cypher, _ = extract_call(neo4j_session, 1)
        assert "OPTIONAL MATCH (u)-[old_span:SPANS]->(:Sentence)" in cypher
        assert "det.method IN ['name', 'gender', 'unresolved', 'manual']" in cypher
        assert "MERGE (u)-[spoken:SPOKEN_BY {method: row.speaker.method}]->(c)" in cypher
        assert "spoken.confidence = row.speaker.confidence" in cypher
        assert "spoken.reference = row.speaker.reference" in cypher
        assert "MERGE (u)-[r:SPANS]->(s)" in cypher
        assert "r.start_token = span.start_token" in cypher

    def test_writes_the_manual_correction_when_the_row_has_one(self, repo, neo4j_session):
        manual = {"character_id": "c-2", "text_changed": True}
        repo.write_utterances("c-1", [{**self._ROW, "manual": manual}], owner=_OWNER)

        cypher, _ = extract_call(neo4j_session, 1)
        assert "FOREACH (correction IN CASE WHEN row.manual IS NULL THEN [] ELSE [row.manual] END |" in cypher
        assert "MERGE (u)-[manual:SPOKEN_BY {method: 'manual'}]->(corrected)" in cypher
        assert "manual.text_changed = correction.text_changed" in cypher

    def test_creates_the_unresolved_sentinel_when_needed(self, repo, neo4j_session):
        repo.write_utterances("c-1", [self._ROW], owner=_OWNER)

        cypher, _ = extract_call(neo4j_session, 1)
        assert "MERGE (c:Chapter {id: row.speaker.character_id})" in cypher
        assert "ON CREATE SET c.category = 'Character', c.title = 'unresolved'" in cypher

    def test_no_rows_still_deletes_the_chapters_utterances(self, repo, neo4j_session):
        repo.write_utterances("c-1", [], owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "DETACH DELETE u" in cypher
        assert params["keep_ids"] == []


class TestLoadUtterance:
    """Behaviour of SentenceRepository.load_utterance()."""

    def test_finds_the_utterance_by_id_in_the_owners_document(self, repo, neo4j_session):
        neo4j_session.run.return_value = []

        repo.load_utterance("u-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert (
            "MATCH (u:Utterance {id: $utterance_id})-[:PART_OF]->(p:Paragraph)"
            "-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})" in cypher
        )
        assert "OPTIONAL MATCH (u)-[spoken:SPOKEN_BY]->(c:Chapter)" in cypher
        assert params == {"utterance_id": "u-1", "owner": _OWNER}

    def test_none_when_no_utterance_matches(self, repo, neo4j_session):
        neo4j_session.run.return_value = []

        assert repo.load_utterance("u-1", owner=_OWNER) is None


class TestListUtterances:  # pylint: disable=too-few-public-methods
    """Behaviour of SentenceRepository.list_utterances()."""

    def test_reads_the_owners_chapters_utterances_in_order(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "id": "u-1",
                "paragraph_id": "p-1",
                "ordinal": 1,
                "text": "Hi.",
                "text_hash": "abcd",
                "edges": [
                    {
                        "character_id": "c-1",
                        "title": "Mary",
                        "method": "name",
                        "confidence": 1.0,
                        "reference": "Mary",
                        "text_changed": None,
                        "speaker_unknown": None,
                        "overrides_manual": None,
                        "reason": None,
                    },
                    {
                        "character_id": None,
                        "title": None,
                        "method": None,
                        "confidence": None,
                        "reference": None,
                        "text_changed": None,
                        "speaker_unknown": None,
                        "overrides_manual": None,
                        "reason": None,
                    },
                ],
            }
        ]

        (record,) = repo.list_utterances("c-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert "ORDER BY rp.index, u.ordinal" in cypher
        assert params == {"chapter_id": "c-1", "owner": _OWNER}
        assert record.id == "u-1" and record.paragraph_id == "p-1" and record.ordinal == 1
        assert [edge.method for edge in record.edges] == ["name"]


class TestListDocumentUtterances:  # pylint: disable=too-few-public-methods
    """Behaviour of SentenceRepository.list_document_utterances()."""

    def test_groups_the_owners_documents_utterances_by_chapter(self, repo, neo4j_session):
        def record(chapter_id: str, utterance_id: str) -> dict[str, Any]:
            return {
                "chapter_id": chapter_id,
                "id": utterance_id,
                "paragraph_id": "p-1",
                "ordinal": 1,
                "text": "Hi.",
                "text_hash": "abcd",
                "edges": [],
            }

        neo4j_session.run.return_value = [record("c-1", "u-1"), record("c-1", "u-2"), record("c-2", "u-3")]

        grouped = repo.list_document_utterances("d-1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(:Document {id: $document_id, owner: $owner})" in cypher
        assert params == {"document_id": "d-1", "owner": _OWNER}
        assert {chapter_id: [r.id for r in records] for chapter_id, records in grouped.items()} == {
            "c-1": ["u-1", "u-2"],
            "c-2": ["u-3"],
        }


class TestStampModelSpeakers:  # pylint: disable=too-few-public-methods
    """Behaviour of SentenceRepository.stamp_model_speakers()."""

    def test_replaces_each_utterances_model_edge(self, repo, neo4j_session):
        row = {"utterance_id": "u-1", "character_id": "c-2", "confidence": 0.9, "overrides_manual": True, "reason": "r"}

        repo.stamp_model_speakers([row], owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (u:Utterance {id: row.utterance_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)" in cypher
        assert "(:Document {owner: row.owner})" in cypher
        assert "OPTIONAL MATCH (u)-[old:SPOKEN_BY {method: 'model'}]->(:Chapter)" in cypher
        assert "MERGE (u)-[spoken:SPOKEN_BY {method: 'model'}]->(c)" in cypher
        assert "spoken.overrides_manual = row.overrides_manual" in cypher
        assert "spoken.reason = row.reason" in cypher
        assert params["rows"] == [{**row, "owner": _OWNER}]


class TestClearModelSpeakers:  # pylint: disable=too-few-public-methods
    """Behaviour of SentenceRepository.clear_model_speakers()."""

    def test_deletes_only_the_model_edges_of_the_owners_utterances(self, repo, neo4j_session):
        repo.clear_model_speakers(["u-1"], owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(:Document {owner: row.owner})" in cypher
        assert "MATCH (u)-[old:SPOKEN_BY {method: 'model'}]->(:Chapter)" in cypher
        assert "DELETE old" in cypher
        assert params["rows"] == [{"utterance_id": "u-1", "owner": _OWNER}]


class TestUtteranceTokens:  # pylint: disable=too-few-public-methods
    """Behaviour of SentenceRepository.utterance_tokens()."""

    def test_maps_each_utterance_to_the_tokens_inside_its_spans(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "u-1", "token_ids": ["t1", "t2"]}]

        assert repo.utterance_tokens("c-1", owner=_OWNER) == {"u-1": ["t1", "t2"]}

        cypher, params = extract_call(neo4j_session)
        assert "(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})" in cypher
        assert "MATCH (u)-[r:SPANS]->(s:Sentence)<-[pt:PART_OF]-(t:Token)" in cypher
        assert "WHERE pt.index >= r.start_token AND pt.index <= r.end_token" in cypher
        assert params == {"chapter_id": "c-1", "owner": _OWNER}
