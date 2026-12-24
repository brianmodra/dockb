"""Tests for the point-of-view analyses AccountStore keeps."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from dockb.infrastructure.accounts.pov_analyses import PovAnalysis, PovProblem
from dockb.infrastructure.accounts.store import _SCHEMA_VERSION, AccountStore

_NOW = datetime(2026, 12, 19, 9, 30, tzinfo=timezone.utc)
_FLAGGED = PovAnalysis("He ran.", (PovProblem(0, 7, "Head hop", "He “cannot” know."),))
_CLEAN = PovAnalysis("She hid.", ())


def _store(tmp_path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


def test_analyses_read_back_newest_first_and_a_clean_one_is_kept(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [_FLAGGED], _NOW)
    store.put_pov_analyses("c1", "deep", [_CLEAN], _NOW + timedelta(minutes=1))

    assert _store(tmp_path).list_pov_analyses("c1", "deep") == [_CLEAN, _FLAGGED]


def test_a_new_analysis_of_the_same_text_replaces_the_old_one(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [_FLAGGED], _NOW)

    store.put_pov_analyses("c1", "deep", [PovAnalysis("He ran.", ())], _NOW)

    assert store.list_pov_analyses("c1", "deep") == [PovAnalysis("He ran.", ())]


def test_chapters_and_rules_are_kept_apart(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [_FLAGGED], _NOW)

    assert not store.list_pov_analyses("c2", "deep")
    assert not store.list_pov_analyses("c1", "omniscient")


def test_only_analyses_unseen_since_the_cutoff_expire(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [_FLAGGED, _CLEAN], _NOW)
    store.mark_pov_analyses_seen("c1", "deep", ["She hid."], _NOW + timedelta(days=10))

    store.delete_pov_analyses_unseen_since(_NOW + timedelta(days=5))

    assert store.list_pov_analyses("c1", "deep") == [_CLEAN]


def test_seeing_an_analysis_does_not_make_it_newer(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [_FLAGGED], _NOW)
    store.put_pov_analyses("c1", "deep", [_CLEAN], _NOW + timedelta(minutes=1))

    store.mark_pov_analyses_seen("c1", "deep", ["He ran."], _NOW + timedelta(days=10))

    assert store.list_pov_analyses("c1", "deep") == [_CLEAN, _FLAGGED]


def test_deleting_removes_only_the_named_chapters(tmp_path) -> None:
    store = _store(tmp_path)
    for chapter_id in ("c1", "c2", "c3"):
        store.put_pov_analyses(chapter_id, "deep", [_FLAGGED], _NOW)

    store.delete_pov_records(["c1", "c2"])
    store.delete_pov_records([])

    assert [len(store.list_pov_analyses(chapter_id, "deep")) for chapter_id in ("c1", "c2", "c3")] == [0, 0, 1]


def test_ignored_sentences_belong_to_their_chapter_and_can_be_taken_back(tmp_path) -> None:
    store = _store(tmp_path)
    store.set_pov_sentence_ignored("c1", "He ran.", True, _NOW)
    store.set_pov_sentence_ignored("c1", "He ran.", True, _NOW)
    store.set_pov_sentence_ignored("c1", "She hid.", True, _NOW)
    store.set_pov_sentence_ignored("c1", "She hid.", False, _NOW)

    assert _store(tmp_path).list_ignored_pov_sentences("c1") == {"He ran."}
    assert not store.list_ignored_pov_sentences("c2")


def test_ignoring_outlives_the_analyses_but_not_the_chapter(tmp_path) -> None:
    store = _store(tmp_path)
    store.set_pov_sentence_ignored("c1", "He ran.", True, _NOW)
    store.delete_pov_analyses_unseen_since(_NOW + timedelta(days=1000))
    assert store.list_ignored_pov_sentences("c1") == {"He ran."}

    store.delete_pov_records(["c1"])

    assert not store.list_ignored_pov_sentences("c1")


def test_whether_a_problem_is_ignored_is_not_kept_with_the_analysis(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [PovAnalysis("He ran.", (PovProblem(0, 7, "Head hop", "No.", ignored=True),))], _NOW)

    assert not store.list_pov_analyses("c1", "deep")[0].problems[0].ignored


def test_migration_from_v11_adds_the_table_and_keeps_the_accounts(tmp_path) -> None:
    _store(tmp_path).create_user("abby", email="abby@example.com", display_name="Abby")
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.execute("DROP TABLE pov_analyses")
        connection.execute("DROP TABLE ignored_pov_sentences")
        connection.execute("PRAGMA user_version = 11")
        connection.commit()
    finally:
        connection.close()

    migrated = _store(tmp_path)
    migrated.put_pov_analyses("c1", "deep", [_FLAGGED], _NOW)

    migrated.set_pov_sentence_ignored("c1", "He ran.", True, _NOW)

    assert migrated.list_pov_analyses("c1", "deep") == [_FLAGGED]
    assert migrated.list_ignored_pov_sentences("c1") == {"He ran."}
    assert migrated.get_user("abby") is not None
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA_VERSION
    finally:
        connection.close()


def test_suggestions_are_kept(tmp_path) -> None:
    suggesting = PovAnalysis("He ran.", (PovProblem(0, 7, "Head hop", "No.", suggestion="say what he sees"),))

    _store(tmp_path).put_pov_analyses("c1", "deep", [suggesting], _NOW)

    assert _store(tmp_path).list_pov_analyses("c1", "deep") == [suggesting]


@pytest.mark.parametrize("rewrites", ["", ', "suggested": ["He fled."]'])
def test_an_analysis_kept_without_advice_reads_back_without_a_suggestion(tmp_path, rewrites: str) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [_FLAGGED], _NOW)
    stored = '[{"start": 0, "end": 7, "problem": "Head hop", "explanation": "He “cannot” know."' + rewrites + "}]"
    with sqlite3.connect(tmp_path / "dockb_app.db") as connection:
        connection.execute("UPDATE pov_analyses SET problems = ?", (stored,))

    assert store.list_pov_analyses("c1", "deep") == [_FLAGGED]


def test_an_analysis_kept_with_examples_reads_back_with_its_suggestion_alone(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pov_analyses("c1", "deep", [_FLAGGED], _NOW)
    stored = (
        '[{"start": 0, "end": 7, "problem": "Head hop", "explanation": "No.", '
        '"suggestion": "say what he sees", "examples": ["He fled.", "Off he went."]}]'
    )
    with sqlite3.connect(tmp_path / "dockb_app.db") as connection:
        connection.execute("UPDATE pov_analyses SET problems = ?", (stored,))

    (kept,) = store.list_pov_analyses("c1", "deep")

    assert kept.problems == (PovProblem(0, 7, "Head hop", "No.", suggestion="say what he sees"),)
