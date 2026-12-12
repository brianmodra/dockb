"""When an account's after hours start: the time its save-triggered model work may run."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone, tzinfo
from typing import Any, Protocol, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_AFTER_HOURS_START = time(22, 0)

_HH_MM = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")

_Value = TypeVar("_Value")


@dataclass(frozen=True)
class AfterHours:
    """The local time after hours start, in the time zone that clock is read in."""

    start: time
    time_zone: tzinfo


def server_after_hours() -> AfterHours:
    """After hours for an account that has chosen nothing: the default start in the server's own time zone."""
    server_zone = datetime.now().astimezone().tzinfo
    return AfterHours(DEFAULT_AFTER_HOURS_START, server_zone or timezone.utc)


def next_after_hours_start(after: datetime, after_hours: AfterHours) -> datetime:
    """The first after-hours start strictly later than *after*, as an aware UTC time."""
    local = after.astimezone(after_hours.time_zone)
    start = datetime.combine(local.date(), after_hours.start, tzinfo=after_hours.time_zone)
    if start <= local:
        start = datetime.combine(local.date() + timedelta(days=1), after_hours.start, tzinfo=after_hours.time_zone)
    return start.astimezone(timezone.utc)


class AccountSettingsStore(Protocol):
    """The account store's view an account's after hours are read from."""

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        """The user row with internal id *user_id*, or None."""

    def get_app_state(self, username: str) -> dict[str, Any] | None:
        """The username's app-state row, or None."""


def parse_after_hours_start(text: str) -> time:
    """The ``HH:MM`` 24-hour time in *text*; raises ``ValueError`` for anything else."""
    if not _HH_MM.fullmatch(text):
        raise ValueError(f"{text!r} is not an HH:MM time")
    hours, minutes = text.split(":")
    return time(int(hours), int(minutes))


def parse_time_zone(name: str) -> tzinfo:
    """The IANA time zone *name*; raises ``ValueError`` for a name the system does not know."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(f"{name!r} is not a known time zone") from error


def after_hours_from_settings(start: str | None, time_zone: str | None) -> AfterHours:
    """After hours from an account's stored settings, each unset or unreadable one taking the server default."""
    default = server_after_hours()
    return AfterHours(
        start=_parsed_or(parse_after_hours_start, start, default.start),
        time_zone=_parsed_or(parse_time_zone, time_zone, default.time_zone),
    )


def _parsed_or(parse: Callable[[str], _Value], text: str | None, default: _Value) -> _Value:
    if text is None:
        return default
    try:
        return parse(text)
    except ValueError:
        return default


class AccountAfterHours:  # pylint: disable=too-few-public-methods
    """Read an account's after hours from its stored app state, by account id."""

    def __init__(self, store: AccountSettingsStore) -> None:
        self._store = store

    def __call__(self, owner: str) -> AfterHours:
        user = self._store.get_user_by_id(owner)
        state = self._store.get_app_state(user["username"]) if user is not None else None
        if state is None:
            return server_after_hours()
        return after_hours_from_settings(state.get("after_hours_start"), state.get("time_zone"))
