"""What AI work costs in credits, and whether an account can still pay for it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Protocol

from dockb.exceptions import CreditsExhaustedError
from dockb.infrastructure.accounts.credits import ChargeUnit, CreditCharge, CreditStanding


class CreditJob(str, Enum):
    """The AI work that costs credits; attribution includes the pronouns it asks about first."""

    CHAT = "chat"
    POV = "pov"
    ATTRIBUTION = "attribution"
    MENTION_JUDGE = "mention-judge"


@dataclass(frozen=True)
class Price:
    """One credit for every *units_per_credit* words or calls."""

    unit: ChargeUnit
    units_per_credit: int

    def credits_for(self, quantity: int) -> int:
        """The whole credits that *quantity* costs, rounded up."""
        return -(-quantity // self.units_per_credit)


_CREDITS_BOUGHT_PER_BUFFER_CREDIT = 10

# These are placeholders: README_billing.md §9 lists the real prices as undecided.
PRICES = {
    CreditJob.CHAT: Price(ChargeUnit.CALL, 1),
    CreditJob.POV: Price(ChargeUnit.WORD, 100),
    CreditJob.ATTRIBUTION: Price(ChargeUnit.WORD, 500),
    CreditJob.MENTION_JUDGE: Price(ChargeUnit.CALL, 1),
}


class CreditStore(Protocol):
    """Where credits are counted; AccountStore documents the methods."""

    def get_credit_standing(self, account_id: str) -> CreditStanding:
        """What the account can still spend."""

    def is_admin_account(self, account_id: str) -> bool:
        """Whether the account holds the admin role now."""

    def add_credit_purchase(self, account_id: str, *, credits_bought: int, buffer_size: int, at: datetime) -> None:
        """Add a purchase and its buffer."""

    def add_credit_charge(self, charge: CreditCharge, *, at: datetime) -> CreditStanding:
        """Take a charge from the balance, then from the buffer."""


def utc_now() -> datetime:
    """The current time as an aware UTC datetime."""
    return datetime.now(timezone.utc)


class CreditService:
    """Charges accounts for AI work, and says when one has nothing left to pay with."""

    def __init__(self, store: CreditStore, *, clock: Callable[[], datetime] = utc_now) -> None:
        self._store = store
        self._clock = clock

    def require_available(self, account_id: str) -> None:
        """Raise CreditsExhaustedError unless the account is an administrator's, or has credits, or some buffer and no debt."""
        if self._store.is_admin_account(account_id):
            return
        standing = self._store.get_credit_standing(account_id)
        if standing.balance < 0 or (standing.balance == 0 and standing.buffer_left == 0):
            raise CreditsExhaustedError(account_id)

    def charge(self, account_id: str, job: CreditJob, quantity: int) -> CreditStanding:
        """Charge for *quantity* words or calls of a finished *job*; answers what the account has left.

        An administrator's work is free, so it leaves the ledger and the buffer alone.
        """
        if quantity < 1:
            raise ValueError(f"the quantity charged for must be at least 1, not {quantity}")
        if self._store.is_admin_account(account_id):
            return self._store.get_credit_standing(account_id)
        price = PRICES[job]
        charge = CreditCharge(account_id=account_id, job=job.value, unit=price.unit, quantity=quantity, credits=price.credits_for(quantity))
        return self._store.add_credit_charge(charge, at=self._clock())

    def add_purchased_credits(self, account_id: str, credits_bought: int) -> None:
        """Add a pack that has been paid for, and the buffer that comes with it."""
        if credits_bought < 1:
            raise ValueError(f"the credits bought must be at least 1, not {credits_bought}")
        self._store.add_credit_purchase(
            account_id, credits_bought=credits_bought, buffer_size=credits_bought // _CREDITS_BOUGHT_PER_BUFFER_CREDIT, at=self._clock()
        )
