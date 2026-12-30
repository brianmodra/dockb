"""What each account's OpenAI calls used, one row per call, kept after the account itself is erased."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from dataclasses import astuple, dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum


class UsagePurpose(str, Enum):
    """Everything DockB asks OpenAI for."""

    CHAT = "chat"
    POV = "pov"
    ATTRIBUTION = "attribution"
    PRONOUNS = "pronouns"
    MENTION_JUDGE = "mention-judge"
    PASSAGE_INDEX = "passage-index"
    PASSAGE_EMBEDDING = "passage-embedding"
    VOICE = "voice"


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


@dataclass(frozen=True)
class UsageSelection:
    """The calls a report covers: from *start* up to but not including *end*; an empty filter means every value."""

    start: datetime
    end: datetime
    account_ids: tuple[str, ...] = ()
    purposes: tuple[UsagePurpose, ...] = ()


class UsageKey(str, Enum):
    """What calls can be added up by in the database, where a quarter-hour is the only unit of time."""

    ACCOUNT = "account"
    PURPOSE = "purpose"
    MODEL = "model"
    TIER = "tier"
    QUARTER_HOUR = "quarter_hour"


@dataclass(frozen=True)
class UsageCounts:
    """How many calls there were, how many of them timed out, and the tokens of the others."""

    calls: int = 0
    timed_out: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0

    def __add__(self, other: UsageCounts) -> UsageCounts:
        return UsageCounts(*map(sum, zip(astuple(self), astuple(other), strict=True)))


@dataclass(frozen=True)
class UsageSum:
    """The counts of the calls that share the given keys; a key that was not asked for is None."""

    counts: UsageCounts
    account_id: str | None = None
    purpose: str | None = None
    model: str | None = None
    service_tier: str | None = None
    quarter_hour: datetime | None = None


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


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_QUARTER_HOUR = timedelta(minutes=15)

_KEY_COLUMNS = {
    UsageKey.ACCOUNT: "account_id",
    UsageKey.PURPOSE: "purpose",
    UsageKey.MODEL: "model",
    UsageKey.TIER: "service_tier",
    UsageKey.QUARTER_HOUR: f"occurred_at / {_QUARTER_HOUR // timedelta(milliseconds=1)}",
}


def _first_millisecond_from(instant: datetime) -> int:
    """The first whole millisecond since the epoch that is not before *instant*."""
    return -((_EPOCH - instant) // timedelta(milliseconds=1))


def add_model_usage_table(connection: sqlite3.Connection) -> None:
    """Add the usage table and its indexes to an existing database."""
    connection.executescript(MODEL_USAGE_SCHEMA_SQL)


class ModelUsageStoreMixin:
    """The accessors for model usage, for AccountStore."""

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

    def sum_model_usage(self, selection: UsageSelection, keys: Collection[UsageKey]) -> list[UsageSum]:
        """Add up the calls of *selection* for each combination of *keys* that has any."""
        columns = [_KEY_COLUMNS[key] if key in keys else "NULL" for key in UsageKey]
        grouped = [_KEY_COLUMNS[key] for key in UsageKey if key in keys]
        conditions = ["occurred_at >= ?", "occurred_at < ?"]
        values: list[int | str] = [_first_millisecond_from(selection.start), _first_millisecond_from(selection.end)]
        for column, chosen in (
            ("account_id", selection.account_ids),
            ("purpose", [purpose.value for purpose in selection.purposes]),
        ):
            if chosen:
                conditions.append(f"{column} IN ({', '.join('?' * len(chosen))})")
                values.extend(chosen)
        connection = self._connect()
        try:
            # The column names come from _KEY_COLUMNS and every caller's value is bound, so no input reaches the SQL text.
            rows = connection.execute(
                f"""
                SELECT {", ".join(columns)},
                       COUNT(*), SUM(timed_out), SUM(input_tokens), SUM(cached_tokens), SUM(output_tokens), SUM(reasoning_tokens)
                FROM model_usage
                WHERE {" AND ".join(conditions)}
                {"GROUP BY " + ", ".join(grouped) if grouped else ""}
                """,  # nosec B608
                values,
            ).fetchall()
        finally:
            connection.close()
        return [
            UsageSum(
                counts=UsageCounts(*(count or 0 for count in counts)),
                account_id=account_id,
                purpose=purpose,
                model=model,
                service_tier=service_tier,
                quarter_hour=None if quarter is None else _EPOCH + quarter * _QUARTER_HOUR,
            )
            for account_id, purpose, model, service_tier, quarter, *counts in rows
            if counts[0]
        ]
