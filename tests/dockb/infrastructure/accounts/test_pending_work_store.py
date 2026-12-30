"""Tests for the model work AccountStore keeps waiting for after hours."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from dockb.infrastructure.accounts.pending_work import (
    CHAPTER_ATTRIBUTION,
    CHAPTER_PASSAGES,
    CHAPTER_POV,
    CHAPTER_RETRY,
    CHAPTER_VOICES,
    DOCUMENT_JUDGE,
    PendingWork,
)
from dockb.infrastructure.accounts.store import _SCHEMA_VERSION, AccountStore

_SECRET = "test-secret-key"
_SAVED = datetime(2026, 12, 13, 15, 30, 12, 345678, tzinfo=timezone.utc)


def _store(tmp_path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret=_SECRET)


def test_stored_work_reads_back_as_it_was_written(tmp_path) -> None:
    store = _store(tmp_path)
    chapter = PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=_SAVED)
    character = PendingWork(key="k1", kind=DOCUMENT_JUDGE, owner="acct-1", saved_at=_SAVED + timedelta(minutes=1), document_id="d1")

    store.put_pending_work(chapter)
    store.put_pending_work(character)

    assert _store(tmp_path).list_pending_work() == [chapter, character]


def test_a_later_save_of_the_same_chapter_replaces_its_row(tmp_path) -> None:
    store = _store(tmp_path)
    store.put_pending_work(PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=_SAVED))
    later = PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=_SAVED + timedelta(hours=2))

    store.put_pending_work(later)

    assert store.list_pending_work() == [later]


def test_work_is_listed_oldest_save_first(tmp_path) -> None:
    store = _store(tmp_path)
    newer = PendingWork(key="a", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=_SAVED + timedelta(hours=1))
    older = PendingWork(key="b", kind=CHAPTER_ATTRIBUTION, owner="acct-2", saved_at=_SAVED)

    store.put_pending_work(newer)
    store.put_pending_work(older)

    assert store.list_pending_work() == [older, newer]


def test_deleting_work_removes_only_its_row_and_a_missing_row_is_ignored(tmp_path) -> None:
    store = _store(tmp_path)
    kept = PendingWork(key="c2", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=_SAVED)
    store.put_pending_work(PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=_SAVED))
    store.put_pending_work(kept)

    store.delete_pending_work("c1")
    store.delete_pending_work("missing")

    assert store.list_pending_work() == [kept]


def test_an_unknown_kind_of_work_is_refused(tmp_path) -> None:
    store = _store(tmp_path)

    with pytest.raises(sqlite3.IntegrityError):
        store.put_pending_work(PendingWork(key="c1", kind="something_else", owner="acct-1", saved_at=_SAVED))


def test_migration_from_v13_accepts_pov_work_and_keeps_the_waiting_rows(tmp_path) -> None:
    _store(tmp_path).create_user("abby", email="abby@example.com", display_name="Abby")
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.executescript("""
            DROP TABLE pending_model_work;
            CREATE TABLE pending_model_work (
                key          TEXT PRIMARY KEY,
                kind         TEXT NOT NULL CHECK (kind IN ('chapter_attribution', 'document_judge')),
                owner        TEXT NOT NULL,
                document_id  TEXT,
                saved_at     TEXT NOT NULL
            );
            INSERT INTO pending_model_work VALUES ('k1', 'document_judge', 'acct-1', 'd1', '2026-12-13T15:00:00+00:00');
            PRAGMA user_version = 13;
            """)
    finally:
        connection.close()

    migrated = _store(tmp_path)
    pov_work = PendingWork(key="pov:c1", kind=CHAPTER_POV, owner="acct-1", saved_at=_SAVED + timedelta(days=30))
    migrated.put_pending_work(pov_work)

    waiting = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
    assert migrated.list_pending_work() == [
        PendingWork(key="k1", kind="document_judge", owner="acct-1", saved_at=waiting, document_id="d1"),
        pov_work,
    ]


def test_migration_from_v21_accepts_a_retry_and_keeps_the_waiting_rows(tmp_path) -> None:
    _store(tmp_path).create_user("abby", email="abby@example.com", display_name="Abby")
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.executescript("""
            DROP TABLE pending_model_work;
            CREATE TABLE pending_model_work (
                key          TEXT PRIMARY KEY,
                kind         TEXT NOT NULL CHECK (kind IN ('chapter_attribution', 'document_judge', 'chapter_pov')),
                owner        TEXT NOT NULL,
                document_id  TEXT,
                saved_at     TEXT NOT NULL
            );
            INSERT INTO pending_model_work VALUES ('pov:c1', 'chapter_pov', 'acct-1', NULL, '2026-12-13T15:00:00+00:00');
            PRAGMA user_version = 21;
            """)
    finally:
        connection.close()

    migrated = _store(tmp_path)
    retry = PendingWork(key="retry:c1", kind=CHAPTER_RETRY, owner="acct-1", saved_at=_SAVED + timedelta(days=30))
    migrated.put_pending_work(retry)

    waiting = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
    assert migrated.list_pending_work() == [
        PendingWork(key="pov:c1", kind="chapter_pov", owner="acct-1", saved_at=waiting),
        retry,
    ]


def test_migration_from_v7_adds_the_waiting_work_table(tmp_path) -> None:
    _store(tmp_path).create_user("abby", email="abby@example.com", display_name="Abby")
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.execute("DROP TABLE pending_model_work")
        connection.execute("PRAGMA user_version = 7")
        connection.commit()
    finally:
        connection.close()

    migrated = _store(tmp_path)
    work = PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner="acct-1", saved_at=_SAVED)
    migrated.put_pending_work(work)

    assert migrated.list_pending_work() == [work]
    assert migrated.get_user("abby") is not None
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA_VERSION
    finally:
        connection.close()


def test_migration_from_v24_accepts_passage_work_and_keeps_the_waiting_rows(tmp_path) -> None:
    _store(tmp_path).create_user("abby", email="abby@example.com", display_name="Abby")
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.executescript("""
            DROP TABLE pending_model_work;
            CREATE TABLE pending_model_work (
                key          TEXT PRIMARY KEY,
                kind         TEXT NOT NULL CHECK (kind IN ('chapter_attribution', 'document_judge', 'chapter_pov', 'chapter_retry')),
                owner        TEXT NOT NULL,
                document_id  TEXT,
                saved_at     TEXT NOT NULL
            );
            INSERT INTO pending_model_work VALUES ('retry:c1', 'chapter_retry', 'acct-1', NULL, '2026-12-13T15:00:00+00:00');
            PRAGMA user_version = 24;
            """)
    finally:
        connection.close()

    migrated = _store(tmp_path)
    passages = PendingWork(key="passages:c1", kind=CHAPTER_PASSAGES, owner="acct-1", saved_at=_SAVED + timedelta(days=30))
    migrated.put_pending_work(passages)

    waiting = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
    assert migrated.list_pending_work() == [PendingWork(key="retry:c1", kind=CHAPTER_RETRY, owner="acct-1", saved_at=waiting), passages]


def test_migration_from_v25_accepts_voice_work_and_keeps_the_waiting_rows(tmp_path) -> None:
    _store(tmp_path).create_user("abby", email="abby@example.com", display_name="Abby")
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.executescript("""
            DROP TABLE pending_model_work;
            CREATE TABLE pending_model_work (
                key          TEXT PRIMARY KEY,
                kind         TEXT NOT NULL CHECK (kind IN ('chapter_attribution', 'document_judge',
                    'chapter_pov', 'chapter_retry', 'chapter_passages')),
                owner        TEXT NOT NULL,
                document_id  TEXT,
                saved_at     TEXT NOT NULL
            );
            INSERT INTO pending_model_work VALUES ('retry:c1', 'chapter_retry', 'acct-1', NULL, '2026-12-13T15:00:00+00:00');
            PRAGMA user_version = 25;
            """)
    finally:
        connection.close()

    migrated = _store(tmp_path)
    voices = PendingWork(key="voices:c1", kind=CHAPTER_VOICES, owner="acct-1", saved_at=_SAVED + timedelta(days=30))
    migrated.put_pending_work(voices)

    waiting = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
    assert migrated.list_pending_work() == [PendingWork(key="retry:c1", kind=CHAPTER_RETRY, owner="acct-1", saved_at=waiting), voices]
