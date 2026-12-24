"""The free credits a new account gets once its email address is known to be its owner's."""

from __future__ import annotations

import hashlib
import hmac
import os
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Protocol

from dockb.infrastructure.accounts.credits import WelcomeGrant, WelcomeOutcome

WELCOME_CREDITS = 100

_PER_MONTH_ENV_VAR = "DOCKB_WELCOME_CREDITS_PER_MONTH"
_DEFAULT_PER_MONTH = 10_000
_ADDRESS_KEY_CONTEXT = b"dockb welcome credit address key v1:"


class WelcomeCreditStore(Protocol):  # pylint: disable=too-few-public-methods
    """Where welcome credits are counted; AccountStore documents the method."""

    def add_welcome_credits(self, grant: WelcomeGrant, *, limit: int, since: datetime, at: datetime) -> WelcomeOutcome:
        """Give the grant, or say why not."""


def welcome_credits_per_month() -> int:
    """How many welcome credits the whole server may give in a calendar month."""
    text = os.environ.get(_PER_MONTH_ENV_VAR, "").strip()
    if not text:
        return _DEFAULT_PER_MONTH
    if not text.isdecimal():
        raise ValueError(f"{_PER_MONTH_ENV_VAR} must be a whole number, not {text!r}")
    return int(text)


def utc_now() -> datetime:
    """The current time as an aware UTC datetime."""
    return datetime.now(timezone.utc)


class WelcomeCreditService:  # pylint: disable=too-few-public-methods
    """Gives each account and each email address its welcome credits once."""

    def __init__(self, store: WelcomeCreditStore, *, secret: str, clock: Callable[[], datetime] = utc_now) -> None:
        if not secret.strip():
            raise ValueError("the server secret is empty, so email addresses cannot be hashed")
        self._address_key = hashlib.sha256(_ADDRESS_KEY_CONTEXT + secret.encode("utf-8")).digest()
        self._store = store
        self._clock = clock

    def grant(self, account_id: str, email: str) -> WelcomeOutcome:
        """Give *account_id* its welcome credits; the caller knows that *email* belongs to the account's owner."""
        now = self._clock().astimezone(timezone.utc)
        return self._store.add_welcome_credits(
            WelcomeGrant(account_id=account_id, address_hash=self._address_hash(email), credits=WELCOME_CREDITS),
            limit=welcome_credits_per_month(),
            since=now.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
            at=now,
        )

    def _address_hash(self, email: str) -> str:
        """The address in the form the account store compares it by, hashed with a key, because addresses can be guessed."""
        return hmac.new(self._address_key, email.strip().lower().encode("utf-8"), hashlib.sha256).hexdigest()
