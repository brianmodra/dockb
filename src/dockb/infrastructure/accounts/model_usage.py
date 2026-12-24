"""What each account's OpenAI calls used, one row per call, kept after the account itself is erased."""

from __future__ import annotations

import sqlite3
from dataclasses import astuple, dataclass
from datetime import datetime
from enum import Enum


class UsagePurpose(str, Enum):
    """Everything DockB asks OpenAI for."""

    CHAT = "chat"
    POV = "pov"
    ATTRIBUTION = "attribution"
    PRONOUNS = "pronouns"
    MENTION_JUDGE = "mention-judge"


@dataclass(frozen=True)
class TokenCounts:
    """The tokens of one reply; the cached ones are part of the input, and the reasoning ones part of the output."""

    input_tokens: int
    cached_tokens: int
    output_tokens: int
    reasoning_tokens: int


@dataclass(frozen=True)
class ModelUsage:  # pylint: disable=too-many-instance-attributes
    """One OpenAI call; *tokens* is None when it timed out, because the counts arrive with the answer."""

    occurred_at: datetime
    account_id: str
    purpose: UsagePurpose
    model: str
    service_tier: str
    tokens: TokenCounts | None
    document_id: str | None = None
    chapter_id: str | None = None


MODEL_USAGE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS model_usage (
    id                INTEGER PRIMARY KEY,
    occurred_at       INTEGER NOT NULL,
    account_id        TEXT NOT NULL,
    purpose           TEXT NOT NULL,
    model             TEXT NOT NULL,
    service_tier      TEXT NOT NULL,
    document_id       TEXT,
    chapter_id        TEXT,
    timed_out         INTEGER NOT NULL,
    input_tokens      INTEGER,
    cached_tokens     INTEGER,
    output_tokens     INTEGER,
    reasoning_tokens  INTEGER
);
CREATE INDEX IF NOT EXISTS model_usage_by_time ON model_usage (occurred_at);
CREATE INDEX IF NOT EXISTS model_usage_by_account_and_time ON model_usage (account_id, occurred_at);
"""


def add_model_usage_table(connection: sqlite3.Connection) -> None:
    """Add the usage table and its indexes to an existing database."""
    connection.executescript(MODEL_USAGE_SCHEMA_SQL)


class ModelUsageStoreMixin:  # pylint: disable=too-few-public-methods
    """The accessor for model usage, for AccountStore."""

    def _connect(self) -> sqlite3.Connection:
        raise NotImplementedError

    def add_model_usage(self, usage: ModelUsage) -> None:
        """Store *usage* as one row."""
        tokens = usage.tokens
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO model_usage (
                    occurred_at, account_id, purpose, model, service_tier, document_id, chapter_id,
                    timed_out, input_tokens, cached_tokens, output_tokens, reasoning_tokens
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    round(usage.occurred_at.timestamp() * 1000),
                    usage.account_id,
                    usage.purpose.value,
                    usage.model,
                    usage.service_tier,
                    usage.document_id,
                    usage.chapter_id,
                    int(tokens is None),
                    *((None,) * 4 if tokens is None else astuple(tokens)),
                ),
            )
            connection.commit()
        finally:
            connection.close()
