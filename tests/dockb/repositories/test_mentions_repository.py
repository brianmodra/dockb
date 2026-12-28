"""Tests for MentionsRepository — the four paragraph states and their writes."""

from unittest.mock import MagicMock

import pytest

from dockb.repositories.mentions_repository import MentionsRepository

_OWNER = "acct-1"


def extract_call(mock_session: MagicMock, call_index: int = 0):
    call = mock_session.run.call_args_list[call_index]
    params = call.args[1] if len(call.args) > 1 else call.kwargs
    return call.args[0], params


@pytest.fixture()
def repo(neo4j_session):
    return MentionsRepository(neo4j_session)


class TestParagraphStates:
    """The state query: every paragraph of a scope with its state number."""

    def test_lists_a_chapters_paragraphs_with_states(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "p1", "index": 0, "checked_at": None, "mentions": []},
            {"id": "p2", "index": 1, "checked_at": 1, "mentions": []},
            {"id": "p3", "index": 2, "checked_at": 1, "mentions": [{"character_id": "k1", "stale": False}]},
            {"id": "p4", "index": 3, "checked_at": 1, "mentions": [{"character_id": "k1", "stale": True}]},
        ]

        states = repo.paragraph_states(chapter_id="c1", owner=_OWNER)

        assert states == [
            {"id": "p1", "state": 1, "index": 0, "mentions": []},
            {"id": "p2", "state": 2, "index": 1, "mentions": []},
            {"id": "p3", "state": 3, "index": 2, "mentions": ["k1"]},
            {"id": "p4", "state": 4, "index": 3, "mentions": []},
        ]
        cypher, params = extract_call(neo4j_session)
        assert "Chapter {id: $chapter_id}" in cypher
        assert "owner: $owner" in cypher
        assert params == {"chapter_id": "c1", "owner": _OWNER}

    def test_lists_a_documents_paragraphs_when_no_chapter_is_given(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "p1", "checked_at": None, "mentions": []}]

        repo.paragraph_states(document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "Document {id: $document_id" in cypher
        assert params["document_id"] == "d1"

    def test_a_paragraph_with_any_stale_mention_is_state_4(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "id": "p1",
                "checked_at": 1,
                "mentions": [
                    {"character_id": "k1", "stale": False},
                    {"character_id": "k2", "stale": True},
                ],
            }
        ]

        states = repo.paragraph_states(chapter_id="c1", owner=_OWNER)

        assert states == [{"id": "p1", "state": 4, "index": 0, "mentions": []}]


class TestParagraphVerdicts:  # pylint: disable=too-few-public-methods
    """The structured pass reads full valid verdicts, not just character ids."""

    def test_returns_methods_and_confidences_without_stale_verdicts(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "id": "p1",
                "mentions": [
                    {"character_id": "k1", "method": "name", "confidence": 1.0, "stale": False},
                    {"character_id": "k2", "method": "model", "confidence": 0.8, "stale": True},
                    None,
                ],
            },
            {"id": "p2", "mentions": []},
        ]

        verdicts = repo.paragraph_verdicts(_OWNER, chapter_id="c1")

        assert verdicts == {
            "p1": [{"character_id": "k1", "method": "name", "confidence": 1.0}],
            "p2": [],
        }
        cypher, params = extract_call(neo4j_session)
        assert "coalesce(m.method" in cypher
        assert params == {"chapter_id": "c1", "owner": _OWNER}


class TestDocumentMentions:  # pylint: disable=too-few-public-methods
    """The document's paragraph → character map, valid verdicts only."""

    def test_maps_only_valid_verdicts(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {
                "id": "p1",
                "index": 0,
                "checked_at": 1,
                "mentions": [
                    {"character_id": "k1", "stale": False},
                    {"character_id": "k2", "stale": False},
                ],
            },
            {"id": "p2", "index": 1, "checked_at": 1, "mentions": []},
            {"id": "p3", "index": 2, "checked_at": None, "mentions": []},
            {"id": "p4", "index": 3, "checked_at": 1, "mentions": [{"character_id": "k1", "stale": True}]},
        ]

        result = repo.document_mentions("d1", _OWNER)

        assert result == {"p1": ["k1", "k2"]}
        cypher, params = extract_call(neo4j_session)
        assert "Document {id: $document_id" in cypher
        assert params == {"document_id": "d1", "owner": _OWNER}

    def test_one_chapters_mentions_leave_out_paragraphs_without_a_valid_verdict(self, repo, neo4j_session):
        neo4j_session.run.return_value = [
            {"id": "p1", "index": 0, "checked_at": 1, "mentions": [{"character_id": "k1", "stale": False}]},
            {"id": "p2", "index": 1, "checked_at": 1, "mentions": [{"character_id": "k1", "stale": True}]},
            {"id": "p3", "index": 2, "checked_at": 1, "mentions": []},
        ]

        assert repo.chapter_mentions("c1", _OWNER) == {"p1": ["k1"]}
        cypher, params = extract_call(neo4j_session)
        assert "Document {owner: $owner}" in cypher
        assert params == {"chapter_id": "c1", "owner": _OWNER}


class TestStampVerdicts:
    """Stamping replaces a paragraph's verdicts wholesale and stamps it checked."""

    def test_deletes_old_mentions_and_writes_the_fresh_set(self, repo, neo4j_session):
        repo.stamp(
            "p1",
            [{"character_id": "k1", "method": "name", "confidence": 1.0}],
            owner=_OWNER,
            checked_at="2026-11-05T00:00:00Z",
        )

        cypher, params = extract_call(neo4j_session)
        assert "DETACH DELETE" not in cypher  # the delete is of RELATIONSHIPS only
        assert "DELETE m" in cypher
        assert "owner: $owner" in cypher
        assert "mentions_checked_at = $checked_at" in cypher
        assert params["paragraph_id"] == "p1"
        assert params["owner"] == _OWNER
        assert params["checked_at"] == "2026-11-05T00:00:00Z"
        assert params["verdicts"] == [{"character_id": "k1", "method": "name", "confidence": 1.0}]

    def test_a_partial_tier_1_write_carries_owner_but_no_stamp(self, repo, neo4j_session):
        repo.stamp("p1", [{"character_id": "k1", "method": "name", "confidence": 1.0}], owner=_OWNER)

        _, params = extract_call(neo4j_session)
        assert params["owner"] == _OWNER
        assert params["checked_at"] is None

    def test_stamping_no_verdicts_leaves_a_state_2_paragraph(self, repo, neo4j_session):
        repo.stamp("p1", [], owner=_OWNER, checked_at="2026-11-05T00:00:00Z")

        _, params = extract_call(neo4j_session)
        assert params["verdicts"] == []
        assert params["owner"] == _OWNER
        assert params["checked_at"] == "2026-11-05T00:00:00Z"

    def test_stamp_many_writes_every_paragraph_in_one_query(self, repo, neo4j_session):
        stamps = [
            {
                "paragraph_id": "p1",
                "verdicts": [{"character_id": "k1", "method": "name", "confidence": 1.0}],
                "checked_at": "2026-11-05T00:00:00Z",
            },
            {"paragraph_id": "p2", "verdicts": [], "checked_at": "2026-11-05T00:00:00Z"},
        ]

        repo.stamp_many(stamps, owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "UNWIND $stamps AS stamp" in cypher
        assert "owner: $owner" in cypher
        assert params == {"owner": _OWNER, "stamps": stamps}

    def test_stamp_many_replaces_the_name_links_of_stamps_that_carry_them(self, repo, neo4j_session):
        with_names = {
            "paragraph_id": "p1",
            "verdicts": [{"character_id": "k1", "method": "name", "confidence": 1.0}],
            "checked_at": "2026-11-05T00:00:00Z",
            "names": [{"token_id": "t1", "character_id": "k1"}],
        }
        without_names = {"paragraph_id": "p2", "verdicts": [], "checked_at": "2026-11-05T00:00:00Z"}

        repo.stamp_many([with_names, without_names], owner=_OWNER)

        assert neo4j_session.run.call_count == 2
        cypher, params = extract_call(neo4j_session, 1)
        assert "DELETE n" in cypher
        assert "CREATE (t)-[:NAMES]->(c)" in cypher
        assert cypher.count("owner: $owner") == 2
        assert params["owner"] == _OWNER
        assert params["stamps"] == [with_names]

    def test_stamp_many_without_name_links_runs_only_the_verdict_write(self, repo, neo4j_session):
        repo.stamp_many([{"paragraph_id": "p1", "verdicts": [], "checked_at": "2026-11-05T00:00:00Z"}], owner=_OWNER)

        assert neo4j_session.run.call_count == 1

    def test_stamp_many_with_no_stamps_writes_nothing(self, repo, neo4j_session):
        repo.stamp_many([], owner=_OWNER)

        neo4j_session.run.assert_not_called()


@pytest.mark.parametrize("scope", [{"chapter_id": "c1"}, {"document_id": "d1"}])
def test_a_reset_deletes_the_scopes_name_links(repo, neo4j_session, scope):
    repo.reset(_OWNER, **scope)

    cypher, _params = extract_call(neo4j_session)
    assert "[n:NAMES|REFERS_TO]" in cypher
    assert "DELETE n" in cypher


@pytest.mark.parametrize("scope", [{"chapter_id": "c1"}, {"document_id": "d1"}])
def test_a_reset_forgets_what_the_model_was_last_sent(repo, neo4j_session, scope):
    repo.reset(_OWNER, **scope)

    cypher, _params = extract_call(neo4j_session)
    assert "p.attribution_hash = null" in cypher


class TestMarkStale:
    """Invalidation marks relationships stale, and un-stamps the no-mention verdicts."""

    def test_marks_a_chapters_mentions_stale(self, repo, neo4j_session):
        repo.mark_stale(chapter_id="c1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "stale = true" in cypher
        assert "Chapter {id: $chapter_id}" in cypher
        assert params == {"chapter_id": "c1", "owner": _OWNER}

    def test_marks_a_whole_document_stale(self, repo, neo4j_session):
        repo.mark_stale(document_id="d1", owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "Document {id: $document_id" in cypher
        assert params == {"document_id": "d1", "owner": _OWNER}

    def test_state_2_paragraphs_lose_their_stamp_so_they_return_to_state_1(self, repo, neo4j_session):
        repo.mark_stale(chapter_id="c1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "mentions_checked_at = null" in cypher


def test_marking_changed_names_is_scoped_to_the_owners_manuscript_chapters(repo, neo4j_session):
    names = [{"words": ["adams"], "character_ids": ["k1"]}]

    repo.mark_names_stale("d1", names=names, owner=_OWNER)

    cypher, params = extract_call(neo4j_session)
    assert "Document {id: $document_id, owner: $owner}" in cypher
    assert "category: 'Chapter'" in cypher
    assert params == {"document_id": "d1", "owner": _OWNER, "names": names}


class TestChapterRollup:
    """The chapter's own MENTIONS: a view over its paragraphs' valid verdicts."""

    def test_stamp_chapter_replaces_the_chapters_mentions(self, repo, neo4j_session):
        repo.stamp_chapter("c1", ["k1", "k2"], owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "MATCH (ch:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})" in cypher
        assert "DELETE m" in cypher
        # the delete collapses to ONE chapter row, or the UNWIND below would
        # re-create the rollup once per old relationship (exponential blowup)
        assert "WITH DISTINCT ch" in cypher
        assert params["character_ids"] == ["k1", "k2"]

    def test_mark_stale_also_stales_the_chapters_rollup(self, repo, neo4j_session):
        repo.mark_stale(chapter_id="c1", owner=_OWNER)

        cypher, _ = extract_call(neo4j_session)
        assert "(ch)-[cm:MENTIONS" in cypher
        assert "cm.stale = true" in cypher


def test_token_names_maps_a_chapters_name_tokens_to_character_titles(repo, neo4j_session):
    neo4j_session.run.return_value = [{"token_id": "t1", "title": "Jael"}, {"token_id": "t2", "title": "Ian"}]

    names = repo.token_names(_OWNER, chapter_id="c1")

    assert names == {"t1": "Jael", "t2": "Ian"}
    cypher, params = extract_call(neo4j_session)
    assert "Chapter {id: $chapter_id}" in cypher
    assert "Document {owner: $owner}" in cypher
    assert "-[:NAMES|REFERS_TO]->" in cypher
    assert params == {"chapter_id": "c1", "owner": _OWNER}


class TestAttributionHashes:
    """Each paragraph's record of what the structured attribution pass last judged."""

    def test_reads_the_owned_chapters_paragraph_hashes(self, repo, neo4j_session):
        neo4j_session.run.return_value = [{"id": "p1", "hash": "abc"}, {"id": "p2", "hash": None}]

        assert repo.attribution_hashes("c1", owner=_OWNER) == {"p1": "abc"}
        cypher, params = extract_call(neo4j_session)
        assert "owner: $owner" in cypher
        assert params == {"chapter_id": "c1", "owner": _OWNER}

    def test_stamps_the_owned_paragraphs_hashes_in_one_query(self, repo, neo4j_session):
        repo.stamp_attribution_hashes({"p1": "abc", "p2": "def"}, owner=_OWNER)

        cypher, params = extract_call(neo4j_session)
        assert "owner: $owner" in cypher and "attribution_hash" in cypher
        assert params == {"hashes": [{"paragraph_id": "p1", "hash": "abc"}, {"paragraph_id": "p2", "hash": "def"}], "owner": _OWNER}

    def test_stamping_no_hashes_writes_nothing(self, repo, neo4j_session):
        repo.stamp_attribution_hashes({}, owner=_OWNER)

        neo4j_session.run.assert_not_called()
