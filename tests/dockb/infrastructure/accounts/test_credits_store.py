"""Tests for the credits AccountStore counts for each account."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from dockb.infrastructure.accounts.credits import ChargeUnit, CreditCharge, CreditStanding, WelcomeGrant, WelcomeOutcome
from dockb.infrastructure.accounts.store import _SCHEMA_VERSION, AccountStore

_NOW = datetime(2026, 12, 24, 9, 0, 0, 250000, tzinfo=timezone.utc)
_ACCOUNT = "acct-1"


@pytest.fixture(name="store")
def fixture_store(tmp_path: Path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


def _buy(store: AccountStore, credits_bought: int, buffer_size: int = 0, account_id: str = _ACCOUNT) -> None:
    store.add_credit_purchase(account_id, credits_bought=credits_bought, buffer_size=buffer_size, at=_NOW)


def _spend(store: AccountStore, credits_spent: int, account_id: str = _ACCOUNT) -> CreditStanding:
    charge = CreditCharge(account_id=account_id, job="pov", unit=ChargeUnit.WORD, quantity=350, credits=credits_spent)
    return store.add_credit_charge(charge, at=_NOW)


def _query(tmp_path: Path, sql: str) -> list[dict[str, Any]]:
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    connection.row_factory = sqlite3.Row
    try:
        rows = [dict(row) for row in connection.execute(sql)]
        connection.commit()
        return rows
    finally:
        connection.close()


def test_an_account_that_bought_nothing_has_no_credits_and_no_buffer(store: AccountStore) -> None:
    assert store.get_credit_standing(_ACCOUNT) == CreditStanding(balance=0, buffer_left=0)


def test_the_balance_is_what_was_bought_less_what_was_charged(store: AccountStore) -> None:
    _buy(store, 100, 10)
    _buy(store, 50, 5)

    assert _spend(store, 30) == CreditStanding(balance=120, buffer_left=5)
    assert store.get_credit_standing(_ACCOUNT) == CreditStanding(balance=120, buffer_left=5)


def test_each_row_records_what_it_was_for(store: AccountStore, tmp_path: Path) -> None:
    _buy(store, 20, 10)
    _spend(store, 24)

    at = 1798102800250
    nothing = {"job": None, "unit": None, "quantity": None}
    assert _query(tmp_path, "SELECT * FROM credit_ledger ORDER BY id") == [
        {"id": 1, "occurred_at": at, "account_id": _ACCOUNT, "kind": "purchase", **nothing, "credits": 20, "buffer_credits": 0},
        {
            "id": 2,
            "occurred_at": at,
            "account_id": _ACCOUNT,
            "kind": "charge",
            "job": "pov",
            "unit": "word",
            "quantity": 350,
            "credits": -20,
            "buffer_credits": 4,
        },
    ]


def test_a_charge_the_balance_cannot_cover_takes_the_rest_from_the_buffer(store: AccountStore) -> None:
    _buy(store, 20, 10)

    assert _spend(store, 20) == CreditStanding(balance=0, buffer_left=10)
    assert _spend(store, 4) == CreditStanding(balance=0, buffer_left=6)
    assert _spend(store, 5) == CreditStanding(balance=0, buffer_left=1)


def test_a_charge_that_overruns_the_buffer_leaves_nothing_owed(store: AccountStore) -> None:
    _buy(store, 20, 10)

    assert _spend(store, 45) == CreditStanding(balance=0, buffer_left=0)
    _buy(store, 100, 7)

    assert store.get_credit_standing(_ACCOUNT) == CreditStanding(balance=100, buffer_left=7)


def test_a_purchase_replaces_the_buffer_and_does_not_add_to_it(store: AccountStore) -> None:
    _buy(store, 1000, 100)
    _buy(store, 20, 2)

    assert store.get_credit_standing(_ACCOUNT) == CreditStanding(balance=1020, buffer_left=2)


def test_an_account_without_a_buffer_is_charged_no_more_than_its_balance(store: AccountStore, tmp_path: Path) -> None:
    assert _spend(store, 5) == CreditStanding(balance=0, buffer_left=0)

    assert _query(tmp_path, "SELECT credits, buffer_credits FROM credit_ledger") == [{"credits": 0, "buffer_credits": 5}]


def test_a_charge_on_a_negative_balance_does_not_deepen_it(store: AccountStore, tmp_path: Path) -> None:
    _buy(store, 20, 10)
    _query(
        tmp_path,
        "INSERT INTO credit_ledger (occurred_at, account_id, kind, credits, buffer_credits) VALUES (0, 'acct-1', 'refund', -50, 0)",
    )

    assert _spend(store, 4) == CreditStanding(balance=-30, buffer_left=6)


def test_one_accounts_credits_are_not_anothers(store: AccountStore) -> None:
    _buy(store, 100, 10)
    _buy(store, 7, 1, account_id="acct-2")

    _spend(store, 8, account_id="acct-2")

    assert store.get_credit_standing(_ACCOUNT) == CreditStanding(balance=100, buffer_left=10)
    assert store.get_credit_standing("acct-2") == CreditStanding(balance=0, buffer_left=0)


def test_charges_made_at_once_do_not_spend_the_same_credits(store: AccountStore) -> None:
    _buy(store, 50, 100)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: _spend(store, 3), range(40)))

    assert store.get_credit_standing(_ACCOUNT) == CreditStanding(balance=0, buffer_left=30)


def test_migration_from_v22_adds_the_tables_and_keeps_the_accounts(store: AccountStore, tmp_path: Path) -> None:
    store.create_user("abby", email="abby@example.com", display_name="Abby")
    for statement in ("DROP TABLE credit_ledger", "DROP TABLE credit_buffers", "PRAGMA user_version = 22"):
        _query(tmp_path, statement)

    migrated = AccountStore(base_dir=tmp_path, secret="test-secret-key")
    _buy(migrated, 5, 1)

    assert migrated.get_credit_standing(_ACCOUNT) == CreditStanding(balance=5, buffer_left=1)
    assert migrated.get_user("abby") is not None
    assert _query(tmp_path, "PRAGMA user_version") == [{"user_version": _SCHEMA_VERSION}]


def test_migration_from_v23_adds_the_welcome_addresses_and_keeps_the_ledger(store: AccountStore, tmp_path: Path) -> None:
    store.create_user("abby", email="abby@example.com", display_name="Abby")
    _buy(store, 5, 1)
    for statement in (
        "DROP TABLE welcome_credit_addresses",
        "DROP INDEX credit_ledger_one_welcome_per_account",
        "DROP INDEX credit_ledger_welcome_by_time",
        "PRAGMA user_version = 23",
    ):
        _query(tmp_path, statement)

    migrated = AccountStore(base_dir=tmp_path, secret="test-secret-key")
    grant = WelcomeGrant(account_id=_ACCOUNT, address_hash="hash-1", credits=100)

    assert migrated.add_welcome_credits(grant, limit=100, since=_NOW, at=_NOW) is WelcomeOutcome.GRANTED
    assert migrated.get_credit_standing(_ACCOUNT) == CreditStanding(balance=105, buffer_left=1)
    assert _query(tmp_path, "PRAGMA user_version") == [{"user_version": _SCHEMA_VERSION}]
