"""Tests for the admin role AccountStore keeps on an account."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing

import pytest

from dockb.infrastructure.accounts.store import _SCHEMA_VERSION, AccountStore, UnknownUserError


def _store(tmp_path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


def _admins(store: AccountStore) -> list[str]:
    return [user["username"] for user in store.list_users() if user["is_admin"]]


@pytest.fixture(name="store")
def _store_with_two_accounts(tmp_path) -> AccountStore:
    store = _store(tmp_path)
    store.create_user("abby", email="abby@example.com", display_name="Abby")
    store.create_user("brian", email="brian@example.com", display_name="Brian")
    return store


def test_a_new_account_is_not_an_administrator(store: AccountStore) -> None:
    store.upsert_provider_user("google", "g-1", username="carol", email=None, display_name="Carol", avatar_url=None)

    assert not _admins(store)


def test_only_the_named_account_becomes_an_administrator(store: AccountStore) -> None:
    store.set_admin(" Abby ", True)

    assert _admins(store) == ["abby"]
    user = store.get_user("abby")
    assert user is not None and user["is_admin"]


def test_the_role_can_be_taken_away(store: AccountStore) -> None:
    store.set_admin("abby", True)
    store.set_admin("brian", True)

    store.set_admin("abby", False)

    assert _admins(store) == ["brian"]


def test_an_unknown_account_is_refused(store: AccountStore) -> None:
    with pytest.raises(UnknownUserError):
        store.set_admin("nobody", True)


@pytest.mark.parametrize("is_admin", [True, False])
def test_changing_the_role_ends_no_session(store: AccountStore, is_admin: bool) -> None:
    before = store.get_credentials("abby")

    store.set_admin("abby", is_admin)

    assert store.get_credentials("abby") == before


def _sign_in_through_a_provider(store: AccountStore) -> None:
    store.link_provider_account("abby", "google", "g-1")
    store.upsert_provider_user("google", "g-1", username="abby", email="abby@example.com", display_name="New", avatar_url=None)


def _delete_and_restore(store: AccountStore) -> None:
    store.soft_delete_user("abby")
    store.restore_user("abby")


@pytest.mark.parametrize(
    "change",
    [
        _sign_in_through_a_provider,
        _delete_and_restore,
        lambda store: store.block_user("abby"),
        lambda store: store.set_password_hash("abby", "new-hash"),
        lambda store: store.clear_two_factor("abby"),
        lambda store: store.set_app_state("abby", {"edit_mode": "raw"}),
    ],
)
@pytest.mark.parametrize("is_admin", [True, False])
def test_nothing_else_that_changes_an_account_touches_the_role(
    store: AccountStore, change: Callable[[AccountStore], None], is_admin: bool
) -> None:
    store.set_admin("abby", is_admin)

    change(store)

    assert _admins(store) == (["abby"] if is_admin else [])


def test_migration_from_v18_makes_nobody_an_administrator(tmp_path, store: AccountStore) -> None:
    del store
    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        if "is_admin" in {row[1] for row in connection.execute("PRAGMA table_info(users)")}:
            connection.execute("ALTER TABLE users DROP COLUMN is_admin")
        connection.execute("PRAGMA user_version = 18")
        connection.commit()

    migrated = _store(tmp_path)

    assert not _admins(migrated)
    migrated.set_admin("abby", True)
    assert _admins(migrated) == ["abby"]
    with closing(sqlite3.connect(tmp_path / "dockb_app.db")) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA_VERSION


def test_the_role_is_found_by_account_id_and_not_by_username(store: AccountStore) -> None:
    store.set_admin("abby", True)
    ids = {user["username"]: user["id"] for user in store.list_users()}

    assert store.is_admin_account(ids["abby"]) is True
    assert store.is_admin_account(ids["brian"]) is False
    assert store.is_admin_account("abby") is False
    assert store.is_admin_account("no-such-id") is False
