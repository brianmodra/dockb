"""Tests for DocumentRepository."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from dockb.models.base import DataState
from dockb.models.chapter import Chapter

_SETTINGS = ("nightly_attribution", "nightly_pov_analysis", "nightly_passage_index", "nightly_voice_analysis", "pov_suggestions")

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


class TestSaveNewDocument:
    """Behaviour when document.state == DataState.NEW."""

    def test_merges_document_node_and_unwinds_chapters(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        document.chapters.append(Chapter(text="First chapter."))

        document_repo.save(document)

        cypher, _ = extract_call(neo4j_session)
        assert "MERGE (d:Document" in cypher
        assert "d.title = $title" in cypher
        assert "d.author = $author" in cypher
        assert "UNWIND $chapters" in cypher
        assert "MERGE (chapter:Chapter" in cypher
        assert "MERGE (chapter)-[r:PART_OF]->(d)" in cypher
        assert "SET r.index" in cypher

    def test_passes_document_id(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        document_repo.save(document)

        _, params = extract_call(neo4j_session)
        assert params["document_id"] == document.id

    def test_passes_title_and_author(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        document.title = "Faith"
        document.author = "Paul"
        document_repo.save(document)

        _, params = extract_call(neo4j_session)
        assert params["title"] == "Faith"
        assert params["author"] == "Paul"

    def test_sets_title_key(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        document.title = "Faith"
        document_repo.save(document)

        cypher, _ = extract_call(neo4j_session)
        assert "d.title_key = toLower($title)" in cypher

    def test_sets_narrative_perspective(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        document.narrative_perspective = "third_person_limited"
        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert "d.narrative_perspective = $narrative_perspective" in cypher
        assert params["narrative_perspective"] == "third_person_limited"

    def test_defaults_narrative_perspective_to_empty(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        document_repo.save(document)

        _, params = extract_call(neo4j_session)
        assert params["narrative_perspective"] == ""

    def test_passes_chapter_ids(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        chap = Chapter(text="First chapter.")
        document.chapters.append(chap)

        document_repo.save(document)

        _, params = extract_call(neo4j_session)
        chapters = params["chapters"]
        assert len(chapters) == 1
        assert chapters[0]["id"] == chap.id
        assert "text" not in chapters[0]

    def test_preserves_chapter_order(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        chap_a = Chapter(text="First.")
        chap_b = Chapter(text="Second.")
        document.chapters.append(chap_a)
        document.chapters.append(chap_b)

        document_repo.save(document)

        _, params = extract_call(neo4j_session)
        chapters = params["chapters"]
        assert len(chapters) == 2
        assert chapters[0]["id"] == chap_a.id
        assert chapters[0]["index"] == 0
        assert chapters[1]["id"] == chap_b.id
        assert chapters[1]["index"] == 1

    def test_does_not_include_orphan_cleanup(self, document_repo, neo4j_session, document):
        document.state = DataState.NEW
        document.chapters.append(Chapter(text="Hello."))

        document_repo.save(document)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" not in cypher or "DETACH DELETE" not in cypher


class TestSaveChangedDocument:
    """Behaviour when document.state == DataState.CHANGED."""

    def test_includes_orphan_cleanup(self, document_repo, neo4j_session, document):
        document.state = DataState.CHANGED
        document.chapters.append(Chapter(text="Hello."))

        document_repo.save(document)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH" in cypher
        assert "DETACH DELETE orphan" in cypher
        assert "OPTIONAL MATCH (sb:SceneBreak)-[:PART_OF]->(orphan)" in cypher

    def test_updates_narrative_perspective(self, document_repo, neo4j_session, document):
        document.state = DataState.CHANGED
        document.narrative_perspective = "epistolary"
        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert "d.narrative_perspective = $narrative_perspective" in cypher
        assert params["narrative_perspective"] == "epistolary"

    def test_passes_only_current_chapters_after_removal(self, document_repo, neo4j_session, document):
        document.state = DataState.CHANGED
        chap_a = Chapter(text="Hello.")
        chap_b = Chapter(text="Goodbye.")
        document.chapters.append(chap_a)
        document.chapters.append(chap_b)
        document.delete_child(chap_a.id)

        document_repo.save(document)

        _, params = extract_call(neo4j_session)
        chapters = params["chapters"]
        assert len(chapters) == 1
        assert chapters[0]["id"] == chap_b.id
        assert chapters[0]["index"] == 0


class TestSaveDeletedDocument:  # pylint: disable=too-few-public-methods
    """Behaviour when document.state == DataState.DELETED."""

    def test_detach_deletes_the_document(self, document_repo, neo4j_session, document):
        document.state = DataState.DELETED
        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert "DETACH DELETE" in cypher
        assert params["document_id"] == document.id

    def test_deletes_the_documents_utterances(self, document_repo, neo4j_session, document):
        document.state = DataState.DELETED
        document_repo.save(document)

        cypher, _ = extract_call(neo4j_session)
        assert "OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)" in cypher
        assert "OPTIONAL MATCH (sb:SceneBreak)-[:PART_OF]->(c)" in cypher
        assert "DETACH DELETE sb, u, t, s, p, c, d" in cypher


class TestSaveSkipStates:  # pylint: disable=too-few-public-methods
    """States that should NOT call session.run()."""

    @pytest.mark.parametrize("state", [DataState.SYNC, DataState._])
    def test_skips_run(self, state, document_repo, neo4j_session, document):
        document.state = state
        document_repo.save(document)
        neo4j_session.run.assert_not_called()


class TestSaveDirtyDocument:  # pylint: disable=too-few-public-methods
    """Dirty flag guard."""

    def test_raises_value_error(self, document_repo, neo4j_session, document):
        document.dirty = True
        document.state = DataState.CHANGED
        with pytest.raises(ValueError, match="(?i)dirty"):
            document_repo.save(document)
        neo4j_session.run.assert_not_called()


# ---------------------------------------------------------------------------
# list_all
# ---------------------------------------------------------------------------


class TestListAllDocuments:
    """Behaviour of DocumentRepository.list_all()."""

    def test_returns_ids_from_records(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "d-1", "title": "T1", "author": "A1", "narrative_perspective": "first_person"},
            {"id": "d-2", "title": "T2", "author": "A2", "narrative_perspective": None},
        ]
        result = document_repo.list_all("acct-1")
        assert result == [
            {
                "id": "d-1",
                "title": "T1",
                "author": "A1",
                "narrative_perspective": "first_person",
                "nightly_attribution": False,
                "nightly_pov_analysis": False,
                "nightly_passage_index": False,
                "nightly_voice_analysis": False,
                "pov_suggestions": False,
                "dialogue_quotes": "double",
                "header_name": "",
            },
            {
                "id": "d-2",
                "title": "T2",
                "author": "A2",
                "narrative_perspective": "",
                "nightly_attribution": False,
                "nightly_pov_analysis": False,
                "nightly_passage_index": False,
                "nightly_voice_analysis": False,
                "pov_suggestions": False,
                "dialogue_quotes": "double",
                "header_name": "",
            },
        ]

    def test_returns_empty_list_when_no_documents(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        result = document_repo.list_all("acct-1")
        assert result == []

    def test_runs_list_all_cypher(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        document_repo.list_all("acct-1")
        cypher, _ = extract_call(neo4j_session)
        assert "MATCH (d:Document {owner: $owner})" in cypher
        assert "d.title AS title" in cypher
        assert "d.author AS author" in cypher
        assert "d.narrative_perspective AS narrative_perspective" in cypher

    def test_scopes_the_listing_to_the_owner(self, document_repo, neo4j_session):
        """The picker must not be every user's library.

        A bare ``MATCH (d:Document)`` returns the whole graph, so the owner has to be
        part of the pattern itself: filtering in Python would still have read every
        document, and a document owned by nobody is owned by nobody.
        """
        neo4j_session.run.return_value = []
        document_repo.list_all("acct-1")
        cypher, params = extract_call(neo4j_session)
        assert params == {"owner": "acct-1"}
        assert "WHERE" not in cypher


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


class TestDocumentOwnership:
    """The account id that owns a document, and how reads are scoped by it."""

    def test_new_document_stamps_the_owner(self, document_repo, neo4j_session, document):
        document.owner = "acct-1"
        document.state = DataState.NEW

        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert "d.owner = $owner" in cypher
        assert params["owner"] == "acct-1"

    def test_changed_document_keeps_its_owner(self, document_repo, neo4j_session, document):
        document.owner = "acct-1"
        document.state = DataState.CHANGED

        document_repo.save(document)

        cypher, _ = extract_call(neo4j_session)
        assert "d.owner = $owner" in cypher

    def test_delete_is_scoped_to_the_owner(self, document_repo, neo4j_session, document):
        document.owner = "acct-1"
        document.state = DataState.DELETED

        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id, owner: $owner})" in cypher
        assert params["owner"] == "acct-1"

    def test_load_shell_is_scoped_to_the_owner(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        document_repo.load_shell("d-1", "acct-1")
        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id, owner: $owner})" in cypher
        assert params == {"document_id": "d-1", "owner": "acct-1"}

    def test_load_is_scoped_to_the_owner(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        document_repo.load("d-1", "acct-1")
        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id, owner: $owner})" in cypher
        assert params == {"document_id": "d-1", "owner": "acct-1"}

    def test_loaded_document_carries_its_owner(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"document_id": "d-1", "document_title": "Faith", "document_author": "Paul", "chapter_id": None},
        ]
        doc = document_repo.load_shell("d-1", "acct-1")
        assert doc is not None
        assert doc.owner == "acct-1"

    def test_load_carries_chapter_attributes(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "document_id": "d-1",
                "document_title": "Linchpin",
                "document_author": "Paul",
                "chapter_id": "ch-1",
                "chapter_index": 0,
                "chapter_title": "Karakas",
                "chapter_act": "",
                "chapter_category": "Character",
                "chapter_first_name": "Kiral",
                "chapter_surname": "Karakas",
                "chapter_middle_names": ["Edgar"],
                "chapter_nicknames": ["Adams"],
                "chapter_age": 34,
                "chapter_location": "York",
                "chapter_gender": "male",
                "chapter_pov": "k-other",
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

        doc = document_repo.load("d-1", "acct-1")

        chapter = doc.chapters[0]
        assert chapter.title == "Karakas"
        assert chapter.category == "Character"
        assert chapter.first_name == "Kiral"
        assert chapter.surname == "Karakas"
        assert chapter.middle_names == ["Edgar"]
        assert chapter.nicknames == ["Adams"]
        assert chapter.age == 34
        assert chapter.location == "York"
        assert chapter.gender == "male"
        assert chapter.pov == "k-other"

    def test_load_carries_sentence_dialogue_attrs(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "document_id": "d-1",
                "document_title": "Faith",
                "document_author": "Paul",
                "chapter_id": "ch-1",
                "chapter_index": 0,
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

        doc = document_repo.load("d-1", "acct-1")

        assert doc is not None
        sentence = doc.chapters[0].paragraphs[0].sentences[0]
        assert sentence.is_dialogue is True
        assert sentence.dialogue_start_token == 1
        assert sentence.dialogue_end_token == 3
        assert sentence.dialogue_checked_at == "2026-01-02T03:04:05+00:00"
        assert sentence.dialogue_spans == [(1, 3)]

    def test_load_carries_the_narrative_perspective(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "document_id": "d-1",
                "document_title": "Faith",
                "document_author": "Paul",
                "document_narrative_perspective": "third_person_omniscient",
            },
        ]

        doc = document_repo.load("d-1", "acct-1")

        assert doc is not None
        assert doc.narrative_perspective == "third_person_omniscient"

    def test_load_cypher_returns_the_narrative_perspective(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        document_repo.load("d-1", "acct-1")
        cypher, _params = extract_call(neo4j_session)
        assert "d.narrative_perspective AS document_narrative_perspective" in cypher

    def test_find_summary_returns_the_document_and_its_owner(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "d-1", "title": "Faith", "owner": "acct-1"}]
        assert document_repo.find_summary("d-1") == {"id": "d-1", "title": "Faith", "owner": "acct-1"}

    def test_find_summary_reports_an_unowned_document_as_ownerless(self, document_repo, neo4j_session):
        """Ownership is the absence of the property, so it comes back as None.

        Not ``""``: an empty string is a spelling of "nobody" that
        ``neo4j/repair_empty_document_owners.cypher`` exists to clean up, and a caller
        that treated it as an account id would be asking a graph for a document owned by
        an account called "".
        """
        neo4j_session.run.return_value = [{"id": "d-1", "title": "Faith", "owner": None}]
        assert document_repo.find_summary("d-1") == {"id": "d-1", "title": "Faith", "owner": None}

    def test_find_summary_is_none_for_a_missing_document(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert document_repo.find_summary("ghost") is None

    def test_find_summary_does_not_filter_by_owner(self, document_repo, neo4j_session):
        """It answers for a document the caller does not own — that is its one purpose.

        Scoping this read would make it useless to the CLI paths that resolve a document
        before they can scope themselves to an account, and would leave a soft-deleted
        user's manuscripts unreachable even to the admin command meant to recover them.
        """
        neo4j_session.run.return_value = [{"id": "d-1", "title": "Faith", "owner": "acct-1"}]
        document_repo.find_summary("d-1")
        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id})" in cypher
        assert "owner: $owner" not in cypher
        assert params == {"document_id": "d-1"}

    def test_list_unowned_returns_the_documents_with_no_owner(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "d-1", "title": "Faith"},
            {"id": "d-2", "title": None},
        ]
        assert document_repo.list_unowned() == [{"id": "d-1", "title": "Faith"}, {"id": "d-2", "title": ""}]

    def test_list_unowned_matches_the_absence_of_the_property(self, document_repo, neo4j_session):
        """Also the empty string, which is the older spelling of the same fact.

        A document written by a build that defaulted ``owner`` to ``""`` belongs to
        nobody as surely as one missing the property, and listing it here is what lets
        an operator give it an account instead of leaving it unreachable forever.
        """
        document_repo.list_unowned()
        cypher, _params = extract_call(neo4j_session)
        assert "d.owner IS NULL OR d.owner = ''" in cypher

    def test_assign_owner_gives_the_document_to_the_account(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [{"assigned": 1}]
        assert document_repo.assign_owner("d-1", "acct-1") is True
        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id})" in cypher
        assert "SET d.owner = $owner" in cypher
        assert params == {"document_id": "d-1", "owner": "acct-1"}

    def test_assign_owner_reports_a_document_that_is_no_longer_there(self, document_repo, neo4j_session):
        """So a caller can tell a stamp from a document deleted underneath it."""
        neo4j_session.run.return_value = []
        assert document_repo.assign_owner("d-1", "acct-1") is False

    def test_assign_owner_does_not_filter_by_the_previous_owner(self, document_repo, neo4j_session):
        """Moving ownership *is* the operation.

        Scoping the write to the previous owner would make a transfer impossible, and
        scoping it to the new one would only work for documents nobody owns, which is
        half the reason this exists.
        """
        neo4j_session.run.return_value = [{"assigned": 1}]
        document_repo.assign_owner("d-1", "acct-2")
        cypher, _params = extract_call(neo4j_session)
        assert "owner: $owner" not in cypher.split("SET")[0]


# ---------------------------------------------------------------------------
# load_attrs
# ---------------------------------------------------------------------------


class TestLoadDocumentAttrs:
    """Behaviour of DocumentRepository.load_attrs() — properties only."""

    def test_runs_attrs_cypher_without_hierarchy(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        document_repo.load_attrs("d-1", "acct-1")
        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id, owner: $owner})" in cypher
        assert "d.title AS title" in cypher
        assert "d.author AS author" in cypher
        assert "d.narrative_perspective AS narrative_perspective" in cypher
        assert "Chapter" not in cypher
        assert "Paragraph" not in cypher
        assert "Sentence" not in cypher
        assert "Token" not in cypher
        assert params == {"document_id": "d-1", "owner": "acct-1"}

    def test_returns_the_document_attrs(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "d-1", "title": "Faith", "author": "Paul", "narrative_perspective": "first_person"},
        ]
        assert document_repo.load_attrs("d-1", "acct-1") == {
            "id": "d-1",
            "title": "Faith",
            "author": "Paul",
            "narrative_perspective": "first_person",
            "nightly_attribution": False,
            "nightly_pov_analysis": False,
            "nightly_passage_index": False,
            "nightly_voice_analysis": False,
            "pov_suggestions": False,
            "dialogue_quotes": "double",
            "header_name": "",
        }

    def test_missing_narrative_perspective_reads_as_empty(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "d-1", "title": "Faith", "author": "Paul", "narrative_perspective": None},
        ]
        attrs = document_repo.load_attrs("d-1", "acct-1")
        assert attrs is not None
        assert attrs["narrative_perspective"] == ""

    def test_returns_none_when_document_missing(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert document_repo.load_attrs("ghost", "acct-1") is None


# ---------------------------------------------------------------------------
# count_words
# ---------------------------------------------------------------------------


class TestCountWords:
    """Behaviour of DocumentRepository.count_words() — a word-token aggregate."""

    def test_returns_the_word_count(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [{"word_count": 42}]
        assert document_repo.count_words("d-1", "acct-1") == 42

    def test_reads_a_missing_count_as_zero(self, document_repo, neo4j_session):
        """A document with chapters but no word tokens answers 0, not None."""
        neo4j_session.run.return_value = [{"word_count": 0}]
        assert document_repo.count_words("d-1", "acct-1") == 0

    def test_returns_none_when_the_document_is_absent(self, document_repo, neo4j_session):
        """The MATCH on the document yields no rows, so an unowned id reads absent."""
        neo4j_session.run.return_value = []
        assert document_repo.count_words("ghost", "acct-1") is None

    def test_runs_the_word_count_cypher(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [{"word_count": 1}]
        document_repo.count_words("d-1", "acct-1")
        cypher, _params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id, owner: $owner})" in cypher
        assert "OPTIONAL MATCH" in cypher
        assert "PART_OF" in cypher
        assert "t.type = 'word'" in cypher
        assert "count(t) AS word_count" in cypher

    def test_scopes_the_count_to_the_owner(self, document_repo, neo4j_session):
        """The owner has to be part of the document MATCH itself."""
        neo4j_session.run.return_value = [{"word_count": 0}]
        document_repo.count_words("d-1", "acct-1")
        _cypher, params = extract_call(neo4j_session)
        assert params == {"document_id": "d-1", "owner": "acct-1"}


# ---------------------------------------------------------------------------
# load_shell
# ---------------------------------------------------------------------------


class TestLoadShellDocuments:
    """Behaviour of DocumentRepository.load_shell() — attrs and chapter ids only."""

    def test_runs_shell_cypher_without_hierarchy(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        document_repo.load_shell("d-1", "acct-1")
        cypher, params = extract_call(neo4j_session)
        assert "MATCH (d:Document {id: $document_id, owner: $owner})" in cypher
        assert "c.id AS chapter_id" in cypher
        assert "d.narrative_perspective AS document_narrative_perspective" in cypher
        assert "ORDER BY" in cypher
        assert "Token" not in cypher
        assert "Sentence" not in cypher
        assert "Paragraph" not in cypher
        assert params == {"document_id": "d-1", "owner": "acct-1"}

    def test_returns_none_when_document_missing(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = []
        assert document_repo.load_shell("ghost", "acct-1") is None

    def test_returns_none_when_document_id_absent(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [{"document_id": None, "document_title": None}]
        assert document_repo.load_shell("ghost", "acct-1") is None

    def test_builds_document_attrs(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"document_id": "d-1", "document_title": "Faith", "document_author": "Paul", "chapter_id": None},
        ]
        doc = document_repo.load_shell("d-1", "acct-1")
        assert doc is not None
        assert doc.id == "d-1"
        assert doc.title == "Faith"
        assert doc.author == "Paul"
        assert doc.state == DataState.SYNC
        assert doc.chapters == []

    def test_builds_the_narrative_perspective(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "document_id": "d-1",
                "document_title": "Faith",
                "document_author": "Paul",
                "document_narrative_perspective": "second_person",
                "chapter_id": None,
            },
        ]
        doc = document_repo.load_shell("d-1", "acct-1")
        assert doc is not None
        assert doc.narrative_perspective == "second_person"

    def test_missing_narrative_perspective_reads_as_empty(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"document_id": "d-1", "document_title": "Faith", "document_author": "Paul", "chapter_id": None},
        ]
        doc = document_repo.load_shell("d-1", "acct-1")
        assert doc is not None
        assert doc.narrative_perspective == ""

    def test_builds_chapter_id_stubs(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"document_id": "d-1", "document_title": "Faith", "document_author": "Paul", "chapter_id": "c-1"},
            {"document_id": "d-1", "document_title": "Faith", "document_author": "Paul", "chapter_id": "c-2"},
        ]
        doc = document_repo.load_shell("d-1", "acct-1")
        assert doc is not None
        assert [ch.id for ch in doc.chapters] == ["c-1", "c-2"]
        assert all(ch.state == DataState.SYNC for ch in doc.chapters)
        assert all(not ch.paragraphs for ch in doc.chapters)

    def test_chapter_stubs_are_not_duplicated(self, document_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"document_id": "d-1", "document_title": "Faith", "document_author": "Paul", "chapter_id": "c-1"},
            {"document_id": "d-1", "document_title": "Faith", "document_author": "Paul", "chapter_id": None},
        ]
        doc = document_repo.load_shell("d-1", "acct-1")
        assert doc is not None
        assert [ch.id for ch in doc.chapters] == ["c-1"]


@pytest.mark.parametrize("setting", _SETTINGS)
class TestAiSettings:
    """The document's choices about the work a model does on it."""

    def test_is_written(self, document_repo, neo4j_session, document, setting):
        document.state = DataState.NEW
        setattr(document, setting, True)
        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert f"d.{setting} = ${setting}" in cypher
        assert params[setting] is True

    @pytest.mark.parametrize(("stored", "read"), [(True, True), (None, False)])
    def test_is_read_by_every_load(self, document_repo, neo4j_session, setting, stored, read):
        neo4j_session.run.return_value = [
            {
                "id": "d-1",
                "title": "T",
                "author": "A",
                "document_id": "d-1",
                setting: stored,
                f"document_{setting}": stored,
            }
        ]

        assert getattr(document_repo.load("d-1", "acct-1"), setting) is read
        assert getattr(document_repo.load_shell("d-1", "acct-1"), setting) is read
        assert document_repo.load_attrs("d-1", "acct-1")[setting] is read
        assert document_repo.list_all("acct-1")[0][setting] is read
        for call in neo4j_session.run.call_args_list:
            assert f"d.{setting} AS " in call.args[0]


def test_load_reads_each_chapters_scene_breaks(document_repo, neo4j_session):
    neo4j_session.run.return_value = [
        {"document_id": "d-1", "chapter_id": "c-1", "paragraph_id": "p-1", "chapter_scene_breaks": [["s-1", "p-2"]]},
        {"document_id": "d-1", "chapter_id": "c-1", "paragraph_id": "p-2", "chapter_scene_breaks": [["s-1", "p-2"]]},
        {"document_id": "d-1", "chapter_id": "c-2", "paragraph_id": "p-3", "chapter_scene_breaks": []},
    ]

    document = document_repo.load("d-1", "acct-1")

    assert document is not None
    assert [[(scene.id, scene.before_paragraph_id) for scene in ch.scene_breaks] for ch in document.chapters] == [[("s-1", "p-2")], []]


# ---------------------------------------------------------------------------
# dialogue_quotes
# ---------------------------------------------------------------------------


class TestDialogueQuotes:
    """The kind of quote a document uses travels with every read and write of it."""

    @pytest.mark.parametrize("state", [DataState.NEW, DataState.CHANGED])
    def test_is_saved(self, document_repo, neo4j_session, document, state):
        document.state = state
        document.dialogue_quotes = "single"
        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert "d.dialogue_quotes = $dialogue_quotes" in cypher
        assert params["dialogue_quotes"] == "single"

    @pytest.mark.parametrize(("stored", "expected"), [("single", "single"), ("double", "double"), (None, "double"), ("other", "double")])
    def test_is_read_by_every_load(self, document_repo, neo4j_session, stored, expected):
        neo4j_session.run.return_value = [{"document_id": "d-1", "document_dialogue_quotes": stored}]
        assert document_repo.load("d-1", "acct-1").dialogue_quotes == expected
        assert "d.dialogue_quotes AS document_dialogue_quotes" in neo4j_session.run.call_args.args[0]
        assert document_repo.load_shell("d-1", "acct-1").dialogue_quotes == expected
        assert "d.dialogue_quotes AS document_dialogue_quotes" in neo4j_session.run.call_args.args[0]

    @pytest.mark.parametrize(("stored", "expected"), [("single", "single"), (None, "double")])
    def test_is_read_with_the_attrs(self, document_repo, neo4j_session, stored, expected):
        neo4j_session.run.return_value = [{"id": "d-1", "title": "T", "author": "A", "dialogue_quotes": stored}]
        assert document_repo.load_attrs("d-1", "acct-1")["dialogue_quotes"] == expected
        assert "d.dialogue_quotes AS dialogue_quotes" in neo4j_session.run.call_args.args[0]
        assert document_repo.list_all("acct-1")[0]["dialogue_quotes"] == expected
        assert "d.dialogue_quotes AS dialogue_quotes" in neo4j_session.run.call_args.args[0]


# ---------------------------------------------------------------------------
# header_name
# ---------------------------------------------------------------------------


class TestHeaderName:
    """The name in the running header travels with every read and write of its document."""

    @pytest.mark.parametrize("state", [DataState.NEW, DataState.CHANGED])
    def test_is_saved(self, document_repo, neo4j_session, document, state):
        document.state = state
        document.header_name = "van der Berg"
        document_repo.save(document)

        cypher, params = extract_call(neo4j_session)
        assert "d.header_name = $header_name" in cypher
        assert params["header_name"] == "van der Berg"

    @pytest.mark.parametrize(("stored", "expected"), [("van der Berg", "van der Berg"), (None, "")])
    def test_is_read_by_every_load(self, document_repo, neo4j_session, stored, expected):
        neo4j_session.run.return_value = [{"document_id": "d-1", "document_header_name": stored}]
        for load in (document_repo.load, document_repo.load_shell):
            assert load("d-1", "acct-1").header_name == expected
            assert "d.header_name AS document_header_name" in neo4j_session.run.call_args.args[0]

        neo4j_session.run.return_value = [{"id": "d-1", "title": "T", "author": "A", "header_name": stored}]
        assert document_repo.load_attrs("d-1", "acct-1")["header_name"] == expected
        assert "d.header_name AS header_name" in neo4j_session.run.call_args.args[0]
        assert document_repo.list_all("acct-1")[0]["header_name"] == expected
        assert "d.header_name AS header_name" in neo4j_session.run.call_args.args[0]
