"""Tests for charging accounts for AI work."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from dockb.exceptions import CreditsExhaustedError
from dockb.infrastructure.accounts.credits import ChargeUnit, CreditStanding
from dockb.infrastructure.accounts.store import AccountStore
from dockb.services import credits as credits_module
from dockb.services.credits import PRICES, CreditJob, CreditService, Price

_NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
_ACCOUNT = "acct-1"


@pytest.fixture(name="store")
def fixture_store(tmp_path: Path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


@pytest.fixture(name="service")
def fixture_service(store: AccountStore, monkeypatch: pytest.MonkeyPatch) -> CreditService:
    """A service on a real store, with prices that do not change when the real ones are decided."""
    monkeypatch.setattr(credits_module, "PRICES", {CreditJob.CHAT: Price(ChargeUnit.CALL, 1), CreditJob.POV: Price(ChargeUnit.WORD, 100)})
    return CreditService(store, clock=lambda: _NOW)


def _is_available(service: CreditService, account_id: str = _ACCOUNT) -> bool:
    try:
        service.require_available(account_id)
    except CreditsExhaustedError:
        return False
    return True


def _create_account(store: AccountStore, username: str, *, is_admin: bool) -> str:
    store.create_user(username, email=None, display_name=username)
    store.set_admin(username, is_admin)
    account = store.get_user(username)
    assert account is not None
    return str(account["id"])


def _refund(tmp_path: Path, account_id: str, credits_removed: int) -> None:
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    connection.execute(
        "INSERT INTO credit_ledger (occurred_at, account_id, kind, credits) VALUES (0, ?, 'refund', ?)", (account_id, -credits_removed)
    )
    connection.commit()
    connection.close()


def _ledger_kinds(tmp_path: Path) -> list[str]:
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    kinds = [row[0] for row in connection.execute("SELECT kind FROM credit_ledger ORDER BY id")]
    connection.close()
    return kinds


def test_every_job_has_a_price() -> None:
    assert set(PRICES) == set(CreditJob)


@pytest.mark.parametrize(("words", "expected"), [(1, 1), (99, 1), (100, 1), (101, 2), (85_000, 850)])
def test_a_price_is_rounded_up_to_whole_credits(words: int, expected: int) -> None:
    assert Price(ChargeUnit.WORD, 100).credits_for(words) == expected


@pytest.mark.parametrize("quantity", [0, -1])
def test_a_charge_for_nothing_is_a_mistake(service: CreditService, quantity: int) -> None:
    with pytest.raises(ValueError, match="quantity"):
        service.charge(_ACCOUNT, CreditJob.POV, quantity)


def test_a_new_account_has_nothing_to_spend(service: CreditService) -> None:
    assert not _is_available(service)


def test_a_purchase_brings_a_tenth_of_it_as_buffer_rounded_down(service: CreditService) -> None:
    service.add_purchased_credits(_ACCOUNT, 1019)

    assert service.charge(_ACCOUNT, CreditJob.CHAT, 19) == CreditStanding(balance=1000, buffer_left=101)


@pytest.mark.parametrize("credits_bought", [0, -5])
def test_a_purchase_of_nothing_is_a_mistake(service: CreditService, credits_bought: int) -> None:
    with pytest.raises(ValueError, match="credits"):
        service.add_purchased_credits(_ACCOUNT, credits_bought)


def test_work_goes_on_through_the_buffer_and_stops_when_it_is_used_up(service: CreditService) -> None:
    service.add_purchased_credits(_ACCOUNT, 20)

    assert service.charge(_ACCOUNT, CreditJob.CHAT, 20) == CreditStanding(balance=0, buffer_left=2)
    assert _is_available(service)
    assert service.charge(_ACCOUNT, CreditJob.CHAT, 1) == CreditStanding(balance=0, buffer_left=1)
    assert _is_available(service)
    assert service.charge(_ACCOUNT, CreditJob.CHAT, 1) == CreditStanding(balance=0, buffer_left=0)
    assert not _is_available(service)


def test_a_purchase_lets_work_resume(service: CreditService) -> None:
    service.add_purchased_credits(_ACCOUNT, 5)
    service.charge(_ACCOUNT, CreditJob.CHAT, 9)
    assert not _is_available(service)

    service.add_purchased_credits(_ACCOUNT, 5)

    assert _is_available(service)


def test_one_accounts_credits_do_not_pay_for_another(service: CreditService) -> None:
    service.add_purchased_credits(_ACCOUNT, 100)

    assert not _is_available(service, "acct-2")


def test_a_debt_stops_work_even_with_some_buffer_left(service: CreditService, tmp_path: Path) -> None:
    service.add_purchased_credits(_ACCOUNT, 100)
    _refund(tmp_path, _ACCOUNT, 101)

    assert not _is_available(service)


def test_a_charge_records_its_job_unit_quantity_and_time(service: CreditService, tmp_path: Path) -> None:
    service.charge(_ACCOUNT, CreditJob.POV, 350)

    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    rows = connection.execute("SELECT occurred_at, job, unit, quantity, buffer_credits FROM credit_ledger").fetchall()
    connection.close()
    assert rows == [(int(_NOW.timestamp()) * 1000, "pov", "word", 350, 4)]


def test_an_administrator_without_credits_can_work(service: CreditService, store: AccountStore) -> None:
    assert _is_available(service, _create_account(store, "abby", is_admin=True))


def test_an_administrator_in_debt_can_work(service: CreditService, store: AccountStore, tmp_path: Path) -> None:
    account_id = _create_account(store, "abby", is_admin=True)
    _refund(tmp_path, account_id, 50)

    assert _is_available(service, account_id)


def test_an_administrators_work_takes_no_credits_or_buffer(service: CreditService, store: AccountStore, tmp_path: Path) -> None:
    account_id = _create_account(store, "abby", is_admin=True)
    service.add_purchased_credits(account_id, 20)

    assert service.charge(account_id, CreditJob.CHAT, 21) == CreditStanding(balance=20, buffer_left=2)
    assert store.get_credit_standing(account_id) == CreditStanding(balance=20, buffer_left=2)
    assert _ledger_kinds(tmp_path) == ["purchase"]


def test_a_charge_for_nothing_is_a_mistake_for_an_administrator_too(service: CreditService, store: AccountStore) -> None:
    account_id = _create_account(store, "abby", is_admin=True)

    with pytest.raises(ValueError, match="quantity"):
        service.charge(account_id, CreditJob.CHAT, 0)


def test_an_account_pays_again_once_it_is_no_longer_an_administrator(service: CreditService, store: AccountStore) -> None:
    account_id = _create_account(store, "abby", is_admin=True)
    assert _is_available(service, account_id)
    service.add_purchased_credits(account_id, 1)

    store.set_admin("abby", False)

    assert service.charge(account_id, CreditJob.CHAT, 1) == CreditStanding(balance=0, buffer_left=0)
    assert not _is_available(service, account_id)


def test_an_administrator_does_not_make_other_accounts_free(service: CreditService, store: AccountStore) -> None:
    _create_account(store, "abby", is_admin=True)
    writer_id = _create_account(store, "brian", is_admin=False)
    assert not _is_available(service, writer_id)

    service.add_purchased_credits(writer_id, 20)

    assert service.charge(writer_id, CreditJob.CHAT, 5) == CreditStanding(balance=15, buffer_left=2)
