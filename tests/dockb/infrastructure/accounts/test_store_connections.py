"""How AccountStore prepares its database once and shares it between connections."""

from __future__ import annotations

import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from dockb.infrastructure.accounts import store as store_module
from dockb.infrastructure.accounts.store import _SCHEMA_VERSION, AccountStore

_USERNAME = "abby"


def _store(tmp_path: Path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret")


def _store_with_account(tmp_path: Path) -> AccountStore:
    store = _store(tmp_path)
    store.create_user(_USERNAME, email=None, display_name="Abby")
    return store


def _raw_connection(tmp_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(tmp_path / "dockb_app.db", check_same_thread=False)


def _user_version(tmp_path: Path) -> int:
    with closing(_raw_connection(tmp_path)) as connection:
        return int(connection.execute("PRAGMA user_version").fetchone()[0])


def _set_user_version(tmp_path: Path, version: int) -> None:
    with closing(_raw_connection(tmp_path)) as connection:
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()


def test_later_connections_do_not_run_the_schema_script(tmp_path) -> None:
    store = _store_with_account(tmp_path)
    with closing(_raw_connection(tmp_path)) as connection:
        connection.execute("DROP TABLE document_glossary")
        connection.commit()

    store.get_user(_USERNAME)

    with closing(_raw_connection(tmp_path)) as connection:
        row = connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'document_glossary'").fetchone()
    assert row is None


def test_later_connections_do_not_run_migrations(tmp_path) -> None:
    store = _store_with_account(tmp_path)
    _set_user_version(tmp_path, _SCHEMA_VERSION - 1)

    store.get_user(_USERNAME)

    assert _user_version(tmp_path) == _SCHEMA_VERSION - 1


def test_a_new_store_migrates_a_database_an_earlier_one_left_behind(tmp_path) -> None:
    _store_with_account(tmp_path)
    _set_user_version(tmp_path, _SCHEMA_VERSION - 1)

    _store(tmp_path).get_user(_USERNAME)

    assert _user_version(tmp_path) == _SCHEMA_VERSION


def test_requests_arriving_together_at_startup_migrate_once(tmp_path, monkeypatch) -> None:
    _store_with_account(tmp_path)
    _set_user_version(tmp_path, _SCHEMA_VERSION - 1)
    runs: list[int] = []

    def slow_step(_connection: sqlite3.Connection) -> None:
        runs.append(1)
        time.sleep(0.1)

    monkeypatch.setattr(store_module, "_MIGRATIONS", ((_SCHEMA_VERSION, slow_step),))
    store = _store(tmp_path)
    together = threading.Barrier(8)

    def read_account(_index: int) -> bool:
        together.wait()
        return store.get_user(_USERNAME) is not None

    with ThreadPoolExecutor(8) as pool:
        found = list(pool.map(read_account, range(8)))

    assert found == [True] * 8
    assert len(runs) == 1


def test_a_failed_migration_is_tried_again_by_the_next_connection(tmp_path, monkeypatch) -> None:
    _store_with_account(tmp_path)
    _set_user_version(tmp_path, _SCHEMA_VERSION - 1)
    attempts: list[int] = []

    def fails_the_first_time(_connection: sqlite3.Connection) -> None:
        attempts.append(1)
        if len(attempts) == 1:
            raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(store_module, "_MIGRATIONS", ((_SCHEMA_VERSION, fails_the_first_time),))
    store = _store(tmp_path)

    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        store.get_user(_USERNAME)
    assert _user_version(tmp_path) == _SCHEMA_VERSION - 1

    assert store.get_user(_USERNAME) is not None
    assert _user_version(tmp_path) == _SCHEMA_VERSION


@pytest.mark.parametrize("existing", [False, True])
def test_new_and_existing_databases_use_write_ahead_logging(tmp_path, existing: bool) -> None:
    if existing:
        _store_with_account(tmp_path)
        with closing(_raw_connection(tmp_path)) as connection:
            connection.execute("PRAGMA journal_mode = DELETE")

    _store(tmp_path).get_user(_USERNAME)

    with closing(_raw_connection(tmp_path)) as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_write_completes_while_another_connection_is_reading(tmp_path) -> None:
    store = _store_with_account(tmp_path)
    with closing(_raw_connection(tmp_path)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM users").fetchall()

        store.set_app_state(_USERNAME, {"edit_mode": "raw"})

    state = store.get_app_state(_USERNAME)
    assert state is not None
    assert state["edit_mode"] == "raw"


def test_a_write_waits_for_the_one_before_it(tmp_path) -> None:
    store = _store_with_account(tmp_path)
    with closing(_raw_connection(tmp_path)) as writer, ThreadPoolExecutor(1) as pool:
        writer.execute("BEGIN IMMEDIATE")
        waiting = pool.submit(store.set_app_state, _USERNAME, {"edit_mode": "raw"})
        time.sleep(0.2)
        assert not waiting.done()
        writer.commit()
        waiting.result(timeout=5)

    state = store.get_app_state(_USERNAME)
    assert state is not None
    assert state["edit_mode"] == "raw"
