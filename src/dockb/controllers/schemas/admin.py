"""Schemas for the administrator's usage report."""

from __future__ import annotations

from pydantic import BaseModel


class UsageAccount(BaseModel):
    """An account the report can be limited to; *deleted* marks a soft-deleted one."""

    id: str
    username: str
    deleted: bool


class UsageFiltersResponse(BaseModel):
    """The accounts and purposes to choose from."""

    accounts: list[UsageAccount]
    purposes: list[str]


class UsageCountsWire(BaseModel):
    """The counts of a group of calls; *calls* includes the timed-out ones, which add no tokens."""

    calls: int
    timed_out: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    reasoning_tokens: int


class UsageRow(UsageCountsWire):
    """One group's counts; a field the report is not grouped by is null, and so is an erased account's username."""

    time: str | None
    account_id: str | None
    username: str | None
    purpose: str | None
    model: str | None
    service_tier: str | None


class UsageReportResponse(BaseModel):
    """The groups that have calls, and the total of the whole selection."""

    rows: list[UsageRow]
    total: UsageCountsWire
