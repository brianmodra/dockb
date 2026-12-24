"""Tests for the credits a new account gets."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from dockb.infrastructure.accounts.credits import CreditStanding, WelcomeOutcome
from dockb.infrastructure.accounts.store import AccountStore
from dockb.services.welcome_credits import WelcomeCreditService, welcome_credits_per_month

_LIMIT = "DOCKB_WELCOME_CREDITS_PER_MONTH"


class _Clock:  # pylint: disable=too-few-public-methods
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture(name="clock")
def fixture_clock() -> _Clock:
    return _Clock()


@pytest.fixture(name="store")
def fixture_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountStore:
    monkeypatch.delenv(_LIMIT, raising=False)
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


@pytest.fixture(name="service")
def fixture_service(store: AccountStore, clock: _Clock) -> WelcomeCreditService:
    return WelcomeCreditService(store, secret="test-secret-key", clock=clock)


def _balance(store: AccountStore, account_id: str) -> int:
    return store.get_credit_standing(account_id).balance


def test_a_new_account_gets_a_hundred_credits_and_no_buffer(service: WelcomeCreditService, store: AccountStore) -> None:
    assert service.grant("acct-1", "abby@example.com") is WelcomeOutcome.GRANTED

    assert store.get_credit_standing("acct-1") == CreditStanding(balance=100, buffer_left=0)


def test_an_account_gets_them_once_even_with_another_address(service: WelcomeCreditService, store: AccountStore) -> None:
    service.grant("acct-1", "abby@example.com")

    assert service.grant("acct-1", "other@example.com") is WelcomeOutcome.ALREADY_GIVEN

    assert _balance(store, "acct-1") == 100
    assert service.grant("acct-2", "other@example.com") is WelcomeOutcome.GRANTED


@pytest.mark.parametrize("address", ["abby@example.com", " Abby@Example.COM "])
def test_an_address_gets_them_once_even_for_a_later_account(service: WelcomeCreditService, store: AccountStore, address: str) -> None:
    service.grant("acct-1", "abby@example.com")

    assert service.grant("acct-2", address) is WelcomeOutcome.ALREADY_GIVEN

    assert _balance(store, "acct-2") == 0


def test_a_purchase_does_not_stand_in_for_the_welcome_credits(service: WelcomeCreditService, store: AccountStore, clock: _Clock) -> None:
    store.add_credit_purchase("acct-1", credits_bought=20_000, buffer_size=0, at=clock.now)

    assert service.grant("acct-1", "abby@example.com") is WelcomeOutcome.GRANTED


def test_the_address_is_not_kept_in_a_form_that_can_be_read_or_guessed(service: WelcomeCreditService, tmp_path: Path) -> None:
    import hashlib  # pylint: disable=import-outside-toplevel

    service.grant("acct-1", "abby@example.com")

    stored = b"".join(path.read_bytes() for path in tmp_path.glob("dockb_app.db*"))
    assert b"abby@example.com" not in stored
    assert hashlib.sha256(b"abby@example.com").hexdigest().encode() not in stored


def test_the_month_ends_the_grants_at_its_limit_and_the_next_one_resumes_them(
    service: WelcomeCreditService, store: AccountStore, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_LIMIT, "250")
    clock.now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert service.grant("acct-1", "one@example.com") is WelcomeOutcome.GRANTED
    clock.now = datetime(2027, 1, 1, tzinfo=timezone.utc) - timedelta(milliseconds=1)
    assert service.grant("acct-2", "two@example.com") is WelcomeOutcome.GRANTED

    assert service.grant("acct-3", "three@example.com") is WelcomeOutcome.MONTH_USED_UP
    assert _balance(store, "acct-3") == 0

    clock.now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert service.grant("acct-3", "three@example.com") is WelcomeOutcome.GRANTED


def test_the_month_can_be_used_up_exactly(service: WelcomeCreditService, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_LIMIT, "100")

    assert service.grant("acct-1", "one@example.com") is WelcomeOutcome.GRANTED
    assert service.grant("acct-2", "two@example.com") is WelcomeOutcome.MONTH_USED_UP


def test_grants_made_at_once_do_not_pass_the_limit(
    service: WelcomeCreditService, store: AccountStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_LIMIT, "300")

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda n: service.grant(f"acct-{n}", f"{n}@example.com"), range(20)))

    assert outcomes.count(WelcomeOutcome.GRANTED) == 3
    assert sum(_balance(store, f"acct-{n}") for n in range(20)) == 300


@pytest.mark.parametrize(("text", "expected"), [("", 10_000), (" ", 10_000), ("0", 0), ("2500", 2500)])
def test_the_monthly_limit_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch, text: str, expected: int) -> None:
    monkeypatch.setenv(_LIMIT, text)
    assert welcome_credits_per_month() == expected


@pytest.mark.parametrize("text", ["-1", "many", "1.5"])
def test_a_monthly_limit_that_is_not_a_whole_number_is_refused(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setenv(_LIMIT, text)
    with pytest.raises(ValueError, match=_LIMIT):
        welcome_credits_per_month()


def test_a_blank_secret_is_refused(store: AccountStore) -> None:
    with pytest.raises(ValueError, match="secret"):
        WelcomeCreditService(store, secret=" ")
