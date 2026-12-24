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


@pytest.fixture(name="service")
def fixture_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CreditService:
    """A service on a real store, with prices that do not change when the real ones are decided."""
    monkeypatch.setattr(credits_module, "PRICES", {CreditJob.CHAT: Price(ChargeUnit.CALL, 1), CreditJob.POV: Price(ChargeUnit.WORD, 100)})
    return CreditService(AccountStore(base_dir=tmp_path, secret="test-secret-key"), clock=lambda: _NOW)


def _is_available(service: CreditService, account_id: str = _ACCOUNT) -> bool:
    try:
        service.require_available(account_id)
    except CreditsExhaustedError:
        return False
    return True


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
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    connection.execute("INSERT INTO credit_ledger (occurred_at, account_id, kind, credits) VALUES (0, 'acct-1', 'refund', -101)")
    connection.commit()
    connection.close()

    assert not _is_available(service)


def test_a_charge_records_its_job_unit_quantity_and_time(service: CreditService, tmp_path: Path) -> None:
    service.charge(_ACCOUNT, CreditJob.POV, 350)

    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    rows = connection.execute("SELECT occurred_at, job, unit, quantity, buffer_credits FROM credit_ledger").fetchall()
    connection.close()
    assert rows == [(int(_NOW.timestamp()) * 1000, "pov", "word", 350, 4)]
