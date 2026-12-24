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


class ChargeUnit(str, Enum):
    """What a job is charged by."""

    WORD = "word"
    CALL = "call"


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
