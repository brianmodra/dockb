"""Reports what accounts used on OpenAI, by account, purpose, model, tier and local time."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, tzinfo
from enum import Enum
from functools import partial
from typing import Any, NamedTuple, Protocol

from dockb.infrastructure.accounts.model_usage import UsageCounts, UsageKey, UsageSelection, UsageSum


class UsageGrouping(str, Enum):
    """What a report can have a row for each of."""

    ACCOUNT = "account"
    PURPOSE = "purpose"
    MODEL = "model"
    TIER = "tier"
    HOUR = "hour"
    DAY = "day"
    MONTH = "month"


@dataclass(frozen=True)
class ReportAccount:
    """An account a report can be limited to."""

    id: str
    username: str
    deleted: bool


@dataclass(frozen=True)
class UsageReportRow:
    """One group's counts; a field the report is not grouped by is None, and so is an erased account's username."""

    counts: UsageCounts
    account_id: str | None = None
    username: str | None = None
    purpose: str | None = None
    model: str | None = None
    service_tier: str | None = None
    time: str | None = None


@dataclass(frozen=True)
class UsageReport:
    """The rows, ordered by time, username, purpose, model and tier, and the total of the whole selection."""

    rows: list[UsageReportRow]
    total: UsageCounts


_KEYS = {
    UsageGrouping.ACCOUNT: UsageKey.ACCOUNT,
    UsageGrouping.PURPOSE: UsageKey.PURPOSE,
    UsageGrouping.MODEL: UsageKey.MODEL,
    UsageGrouping.TIER: UsageKey.TIER,
    UsageGrouping.HOUR: UsageKey.QUARTER_HOUR,
    UsageGrouping.DAY: UsageKey.QUARTER_HOUR,
    UsageGrouping.MONTH: UsageKey.QUARTER_HOUR,
}
_UNITS_OF_TIME = {UsageGrouping.HOUR, UsageGrouping.DAY, UsageGrouping.MONTH}


class InvalidReportError(ValueError):
    """The groupings asked for cannot make one report."""


class UsageStore(Protocol):
    """Where usage and accounts are read; AccountStore documents the methods."""

    def sum_model_usage(self, selection: UsageSelection, keys: Collection[UsageKey]) -> list[UsageSum]:
        """The selection's sums."""

    def list_users(self) -> list[dict[str, Any]]:
        """Every account."""


class UsageReportService:
    """Builds usage reports for administrators."""

    def __init__(self, store: UsageStore) -> None:
        self._store = store

    def accounts(self) -> list[ReportAccount]:
        """Every account by username, including the soft-deleted ones."""
        accounts = [ReportAccount(str(user["id"]), user["username"], user["deleted_at"] is not None) for user in self._store.list_users()]
        return sorted(accounts, key=lambda account: account.username)

    def report(self, selection: UsageSelection, group_by: Collection[UsageGrouping], time_zone: tzinfo | None = None) -> UsageReport:
        """Add up *selection*, with one row for each group that has calls.

        *time_zone* decides where an hour, day or month begins, and is required to group by one of them.
        """
        units = _UNITS_OF_TIME & set(group_by)
        if len(units) > 1:
            raise InvalidReportError("group_by takes at most one of hour, day or month")
        if units and time_zone is None:
            raise InvalidReportError("time_zone is required to group by hour, day or month")
        unit = next(iter(units), None)
        sums = self._store.sum_model_usage(selection, {_KEYS[grouping] for grouping in group_by})
        total = sum((one.counts for one in sums), UsageCounts())
        if not group_by:
            return UsageReport([], total)

        groups: dict[_Group, UsageCounts] = {}
        for one in sums:
            time = None if unit is None or one.quarter_hour is None else _local_time(one.quarter_hour.astimezone(time_zone), unit)
            group = _Group(time, one.account_id, one.purpose, one.model, one.service_tier)
            groups[group] = groups.get(group, UsageCounts()) + one.counts
        usernames = {account.id: account.username for account in self.accounts()}
        rows = [
            UsageReportRow(counts, username=usernames.get(group.account_id or ""), **group._asdict()) for group, counts in groups.items()
        ]
        return UsageReport(sorted(rows, key=partial(_row_order, unit=unit)), total)


class _Group(NamedTuple):
    time: str | None
    account_id: str | None
    purpose: str | None
    model: str | None
    service_tier: str | None


def _local_time(local: datetime, unit: UsageGrouping) -> str:
    """The name of the hour, day or month that *local* is in; an hour's offset tells apart two of the same name."""
    if unit is UsageGrouping.HOUR:
        return local.replace(minute=0).isoformat(timespec="minutes")
    return local.strftime("%Y-%m-%d" if unit is UsageGrouping.DAY else "%Y-%m")


def _row_order(row: UsageReportRow, unit: UsageGrouping | None) -> tuple[float, str, bool, str, str, str, str, str]:
    """By time, username, purpose, model and tier, with the erased accounts after the others.

    Hours are ordered by instant, because their names do not sort by time when the clocks go back.
    """
    instant = datetime.fromisoformat(row.time).timestamp() if row.time and unit is UsageGrouping.HOUR else 0.0
    name = "" if unit is UsageGrouping.HOUR else row.time or ""
    return (
        instant,
        name,
        row.username is None,
        row.username or "",
        row.account_id or "",
        row.purpose or "",
        row.model or "",
        row.service_tier or "",
    )
