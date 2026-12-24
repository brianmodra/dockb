"""Each account's credits: a ledger that only grows, and the buffer its last purchase allowed."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class LedgerKind(str, Enum):
    """Why a ledger row was written."""

    PURCHASE = "purchase"
    CHARGE = "charge"
    WELCOME = "welcome"


class ChargeUnit(str, Enum):
    """What a job is charged by."""

    WORD = "word"
    CALL = "call"


class WelcomeOutcome(Enum):
    """What came of asking for an account's welcome credits."""

    GRANTED = "granted"
    ALREADY_GIVEN = "already given"
    MONTH_USED_UP = "month used up"


@dataclass(frozen=True)
class WelcomeGrant:
    """Welcome credits for one account, whose email address is known only by *address_hash*."""

    account_id: str
    address_hash: str
    credits: int


@dataclass(frozen=True)
class CreditCharge:
    """What one finished job costs; *credits* is positive."""

    account_id: str
    job: str
    unit: ChargeUnit
    quantity: int
    credits: int


@dataclass(frozen=True)
class CreditStanding:
    """What an account can still spend; a refund of spent credits makes *balance* negative."""

    balance: int
    buffer_left: int


CREDITS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS credit_ledger (
    id              INTEGER PRIMARY KEY,
    occurred_at     INTEGER NOT NULL,
    account_id      TEXT NOT NULL,
    kind            TEXT NOT NULL,
    job             TEXT,
    unit            TEXT,
    quantity        INTEGER,
    credits         INTEGER NOT NULL,
    buffer_credits  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS credit_ledger_by_account ON credit_ledger (account_id);
CREATE TABLE IF NOT EXISTS credit_buffers (
    account_id  TEXT PRIMARY KEY,
    size        INTEGER NOT NULL,
    used        INTEGER NOT NULL DEFAULT 0
);
"""


WELCOME_CREDITS_SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS welcome_credit_addresses (
    address_hash  TEXT PRIMARY KEY
);
CREATE UNIQUE INDEX IF NOT EXISTS credit_ledger_one_welcome_per_account
    ON credit_ledger (account_id) WHERE kind = '{LedgerKind.WELCOME.value}';
CREATE INDEX IF NOT EXISTS credit_ledger_welcome_by_time
    ON credit_ledger (occurred_at) WHERE kind = '{LedgerKind.WELCOME.value}';
"""


def _milliseconds(instant: datetime) -> int:
    return round(instant.timestamp() * 1000)


def _standing(connection: sqlite3.Connection, account_id: str) -> CreditStanding:
    balance, buffer_left = connection.execute(
        """
        SELECT (SELECT COALESCE(SUM(credits), 0) FROM credit_ledger WHERE account_id = :account_id),
               (SELECT MAX(size - used, 0) FROM credit_buffers WHERE account_id = :account_id)
        """,
        {"account_id": account_id},
    ).fetchone()
    return CreditStanding(balance=balance, buffer_left=buffer_left or 0)


def add_credit_tables(connection: sqlite3.Connection) -> None:
    """Add the ledger and the buffers to an existing database."""
    connection.executescript(CREDITS_SCHEMA_SQL)


def add_welcome_credit_addresses(connection: sqlite3.Connection) -> None:
    """Add the addresses that have had welcome credits, and the indexes, to an existing database."""
    connection.executescript(WELCOME_CREDITS_SCHEMA_SQL)


class CreditStoreMixin:
    """The accessors for credits, for AccountStore."""

    def _connect(self) -> sqlite3.Connection:
        raise NotImplementedError

    def get_credit_standing(self, account_id: str) -> CreditStanding:
        """What *account_id* can still spend; nothing for an account the ledger does not know."""
        connection = self._connect()
        try:
            return _standing(connection, account_id)
        finally:
            connection.close()

    def is_admin_account(self, account_id: str) -> bool:
        """Whether the account with the id *account_id* holds the admin role now."""
        connection = self._connect()
        try:
            row = connection.execute("SELECT is_admin FROM users WHERE id = ?", (account_id,)).fetchone()
        finally:
            connection.close()
        return bool(row and row[0])

    def add_credit_purchase(self, account_id: str, *, credits_bought: int, buffer_size: int, at: datetime) -> None:
        """Add bought credits, and replace the account's buffer with an unused one of *buffer_size*."""
        connection = self._connect()
        try:
            connection.execute(
                "INSERT INTO credit_ledger (occurred_at, account_id, kind, credits) VALUES (?, ?, ?, ?)",
                (_milliseconds(at), account_id, LedgerKind.PURCHASE.value, credits_bought),
            )
            connection.execute(
                """
                INSERT INTO credit_buffers (account_id, size) VALUES (?, ?)
                ON CONFLICT (account_id) DO UPDATE SET size = excluded.size, used = 0
                """,
                (account_id, buffer_size),
            )
            connection.commit()
        finally:
            connection.close()

    def add_credit_charge(self, charge: CreditCharge, *, at: datetime) -> CreditStanding:
        """Take *charge* from the balance down to zero and the rest from the buffer; answers what is left."""
        connection = self._connect()
        try:
            # The write lock is taken before the balance is read, so that no other charge can spend it in between.
            connection.execute("BEGIN IMMEDIATE")
            balance = _standing(connection, charge.account_id).balance
            from_balance = min(charge.credits, max(balance, 0))
            from_buffer = charge.credits - from_balance
            connection.execute(
                """
                INSERT INTO credit_ledger (occurred_at, account_id, kind, job, unit, quantity, credits, buffer_credits)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _milliseconds(at),
                    charge.account_id,
                    LedgerKind.CHARGE.value,
                    charge.job,
                    charge.unit.value,
                    charge.quantity,
                    -from_balance,
                    from_buffer,
                ),
            )
            connection.execute("UPDATE credit_buffers SET used = used + ? WHERE account_id = ?", (from_buffer, charge.account_id))
            standing = _standing(connection, charge.account_id)
            connection.commit()
            return standing
        finally:
            connection.close()

    def add_welcome_credits(self, grant: WelcomeGrant, *, limit: int, since: datetime, at: datetime) -> WelcomeOutcome:
        """Give *grant* once per account and address, unless all welcome credits given from *since* would pass *limit*."""
        connection = self._connect()
        try:
            # The write lock is taken before the checks, so that grants made at once cannot pass the limit together.
            connection.execute("BEGIN IMMEDIATE")
            already_given = connection.execute(
                """
                SELECT EXISTS (SELECT 1 FROM welcome_credit_addresses WHERE address_hash = ?)
                    OR EXISTS (SELECT 1 FROM credit_ledger WHERE kind = 'welcome' AND account_id = ?)
                """,
                (grant.address_hash, grant.account_id),
            ).fetchone()[0]
            if already_given:
                return WelcomeOutcome.ALREADY_GIVEN
            given = connection.execute(
                "SELECT COALESCE(SUM(credits), 0) FROM credit_ledger WHERE kind = 'welcome' AND occurred_at >= ?",
                (_milliseconds(since),),
            ).fetchone()[0]
            if given + grant.credits > limit:
                return WelcomeOutcome.MONTH_USED_UP
            connection.execute("INSERT INTO welcome_credit_addresses (address_hash) VALUES (?)", (grant.address_hash,))
            connection.execute(
                "INSERT INTO credit_ledger (occurred_at, account_id, kind, credits) VALUES (?, ?, ?, ?)",
                (_milliseconds(at), grant.account_id, LedgerKind.WELCOME.value, grant.credits),
            )
            connection.commit()
            return WelcomeOutcome.GRANTED
        finally:
            connection.close()
