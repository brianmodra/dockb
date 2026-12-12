"""When an account's after hours start: the time its save-triggered model work may run."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone, tzinfo

DEFAULT_AFTER_HOURS_START = time(22, 0)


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
