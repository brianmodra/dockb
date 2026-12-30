"""Tests for the OpenAI usage AccountStore records."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage, TokenCounts, UsagePurpose
from dockb.infrastructure.accounts.store import _SCHEMA_VERSION, AccountStore

_ANSWERED = datetime(2026, 12, 24, 9, 30, 15, 250000, tzinfo=timezone.utc)
_ANSWERED_MS = 1798104615250
_TOKENS = TokenCounts(input_tokens=1200, cached_tokens=1024, output_tokens=340, reasoning_tokens=90)


def _store(tmp_path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


def _rows(tmp_path) -> list[dict[str, Any]]:
    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        connection.row_factory = sqlite3.Row
        return [dict(row) for row in connection.execute("SELECT * FROM model_usage ORDER BY id")]


def _usage(**changes: Any) -> ModelUsage:
    fields: dict[str, Any] = {
        "occurred_at": _ANSWERED,
        "account_id": "acct-1",
        "purpose": UsagePurpose.ATTRIBUTION,
        "model": "gpt-4.1",
        "service_tier": "default",
        "tokens": _TOKENS,
    }
    return ModelUsage(**fields | changes)


def test_a_reply_is_stored_with_every_column(tmp_path) -> None:
    _store(tmp_path).add_model_usage(_usage(document_id="d1", chapter_id="c1"))

    assert _rows(tmp_path) == [
        {
            "id": 1,
            "occurred_at": _ANSWERED_MS,
            "account_id": "acct-1",
            "purpose": "attribution",
            "model": "gpt-4.1",
            "service_tier": "default",
            "document_id": "d1",
            "chapter_id": "c1",
            "timed_out": 0,
            "input_tokens": 1200,
            "cached_tokens": 1024,
            "output_tokens": 340,
            "reasoning_tokens": 90,
        }
    ]


def test_a_timed_out_call_is_marked_and_has_empty_token_columns(tmp_path) -> None:
    _store(tmp_path).add_model_usage(_usage(tokens=None))

    row = _rows(tmp_path)[0]
    assert row["timed_out"] == 1
    assert [row[column] for column in ("input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens")] == [None] * 4


def test_a_call_about_no_document_leaves_both_ids_empty(tmp_path) -> None:
    _store(tmp_path).add_model_usage(_usage())

    assert (_rows(tmp_path)[0]["document_id"], _rows(tmp_path)[0]["chapter_id"]) == (None, None)


def test_a_time_in_another_zone_is_stored_as_the_same_instant(tmp_path) -> None:
    _store(tmp_path).add_model_usage(_usage(occurred_at=_ANSWERED.astimezone(timezone(timedelta(hours=10)))))

    assert _rows(tmp_path)[0]["occurred_at"] == _ANSWERED_MS


def test_two_identical_calls_are_two_rows(tmp_path) -> None:
    store = _store(tmp_path)
    store.add_model_usage(_usage())
    store.add_model_usage(_usage())

    assert len(_rows(tmp_path)) == 2


@pytest.mark.parametrize("purpose", list(UsagePurpose))
def test_every_purpose_is_stored_by_its_own_name(tmp_path, purpose: UsagePurpose) -> None:
    _store(tmp_path).add_model_usage(_usage(purpose=purpose))

    assert _rows(tmp_path)[0]["purpose"] == purpose.value


def test_the_purposes_are_the_ones_in_the_design() -> None:
    assert [purpose.value for purpose in UsagePurpose] == [
        "chat",
        "pov",
        "attribution",
        "pronouns",
        "mention-judge",
        "passage-index",
        "passage-embedding",
        "voice",
    ]


def test_usage_outlives_an_erased_account(tmp_path) -> None:
    store = _store(tmp_path)
    store.create_user("abby", email=None, display_name="Abby")
    user = store.get_user("abby")
    assert user is not None
    store.add_model_usage(_usage(account_id=user["id"]))

    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("DELETE FROM users")
        connection.commit()

    assert [row["account_id"] for row in _rows(tmp_path)] == [user["id"]]


def _indexed_columns(connection: sqlite3.Connection) -> list[list[str]]:
    names = [row[1] for row in connection.execute("PRAGMA index_list(model_usage)")]
    return sorted([row[2] for row in connection.execute(f"PRAGMA index_info({name})")] for name in names)


def test_reports_have_an_index_by_time_and_one_by_account_and_time(tmp_path) -> None:
    _store(tmp_path).list_pending_work()

    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        assert _indexed_columns(connection) == [["account_id", "occurred_at"], ["occurred_at"]]


def test_migration_from_v17_adds_the_table_and_keeps_the_accounts(tmp_path) -> None:
    _store(tmp_path).create_user("abby", email=None, display_name="Abby")
    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        connection.execute("DROP TABLE IF EXISTS model_usage")
        connection.execute("PRAGMA user_version = 17")
        connection.commit()

    migrated = _store(tmp_path)
    migrated.add_model_usage(_usage())

    assert migrated.get_user("abby") is not None
    assert len(_rows(tmp_path)) == 1
    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA_VERSION
        assert len(_indexed_columns(connection)) == 2
