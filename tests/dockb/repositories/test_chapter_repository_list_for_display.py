"""Behaviour of ChapterRepository.list_for_display(): the editor's chapter list rows."""

from typing import Any
from unittest.mock import MagicMock

_OWNER = "acct-1"


def extract_call(mock_session: MagicMock, call_index: int = 0) -> tuple[str, dict[str, Any]]:
    """Return (cypher, params_dict) from the *call_index*-th session.run() call."""
    call = mock_session.run.call_args_list[call_index]
    cypher: str = call.args[0]
    if len(call.args) > 1:
        params: dict[str, Any] = call.args[1]
    else:
        params = call.kwargs
    return cypher, params


class TestListForDisplay:
    """Behaviour of ChapterRepository.list_for_display(): the editor's chapter list rows."""

    def test_returns_the_summary_with_word_count_pov_id_and_mentions(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "id": "ch-1",
                "title": "Opening 1",
                "act": "Act I",
                "category": "Chapter",
                "index": 0,
                "pov": "Jael",
                "pov_id": "k-1",
                "word_count": 2314,
                "mentions": ["k-1", "k-2"],
                "first_name": "",
                "surname": "",
                "nicknames": [],
            }
        ]

        result = chapter_repo.list_for_display("d-1", _OWNER)

        assert result == [
            {
                "id": "ch-1",
                "title": "Opening 1",
                "act": "Act I",
                "category": "Chapter",
                "index": 0,
                "pov": "Jael",
                "pov_id": "k-1",
                "word_count": 2314,
                "mentions": ["k-1", "k-2"],
                "first_name": "",
                "surname": "",
                "nicknames": [],
            }
        ]

    def test_defaults_missing_values(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "ch-1"}]

        row = chapter_repo.list_for_display("d-1", _OWNER)[0]

        assert row == {
            "id": "ch-1",
            "title": "",
            "act": "",
            "category": "Chapter",
            "index": 0,
            "pov": "",
            "pov_id": "",
            "word_count": 0,
            "mentions": [],
            "first_name": "",
            "surname": "",
            "nicknames": [],
        }

    def test_reads_only_the_owners_document_in_chapter_order(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = []

        chapter_repo.list_for_display("d-1", _OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "(d:Document {id: $document_id, owner: $owner})" in cypher
        assert "ORDER BY r.index" in cypher
        assert params == {"document_id": "d-1", "owner": _OWNER}

    def test_a_character_row_carries_the_names_the_editor_search_recognises(self, chapter_repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "id": "k-1",
                "title": "Jael Karakas",
                "category": "Character",
                "first_name": "Jael",
                "surname": "Karakas",
                "nicknames": ["Jay"],
            }
        ]

        row = chapter_repo.list_for_display("d-1", _OWNER)[0]

        assert (row["first_name"], row["surname"], row["nicknames"]) == ("Jael", "Karakas", ["Jay"])
        cypher, _params = extract_call(neo4j_session)
        assert "c.nicknames AS nicknames" in cypher
