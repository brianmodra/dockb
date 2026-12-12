"""Tests for working out when an account's after hours next start."""

from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from dockb.services.after_hours import (
    DEFAULT_AFTER_HOURS_START,
    AfterHours,
    next_after_hours_start,
    server_after_hours,
)

_BRISBANE = ZoneInfo("Australia/Brisbane")
_LONDON = ZoneInfo("Europe/London")


def _utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=timezone.utc)


def test_a_time_before_the_start_gives_that_evenings_start() -> None:
    saved = datetime(2026, 12, 13, 21, 0, tzinfo=_BRISBANE)

    start = next_after_hours_start(saved, AfterHours(time(22, 0), _BRISBANE))

    assert start == datetime(2026, 12, 13, 22, 0, tzinfo=_BRISBANE)
    assert start.tzinfo == timezone.utc


def test_a_time_after_the_start_gives_the_next_evenings_start() -> None:
    saved = datetime(2026, 12, 13, 23, 30, tzinfo=_BRISBANE)

    assert next_after_hours_start(saved, AfterHours(time(22, 0), _BRISBANE)) == datetime(2026, 12, 14, 22, 0, tzinfo=_BRISBANE)


def test_a_time_after_midnight_gives_that_days_start() -> None:
    saved = datetime(2026, 12, 14, 1, 0, tzinfo=_BRISBANE)

    assert next_after_hours_start(saved, AfterHours(time(22, 0), _BRISBANE)) == datetime(2026, 12, 14, 22, 0, tzinfo=_BRISBANE)


def test_a_time_exactly_at_the_start_gives_the_next_evenings_start() -> None:
    saved = datetime(2026, 12, 13, 22, 0, tzinfo=_BRISBANE)

    assert next_after_hours_start(saved, AfterHours(time(22, 0), _BRISBANE)) == datetime(2026, 12, 14, 22, 0, tzinfo=_BRISBANE)


def test_the_start_is_read_in_the_accounts_time_zone_not_utc() -> None:
    saved = _utc(2026, 12, 13, 11, 0)

    start = next_after_hours_start(saved, AfterHours(time(22, 0), _BRISBANE))

    assert start == _utc(2026, 12, 13, 12, 0)


def test_the_start_follows_the_local_clock_across_a_daylight_saving_change() -> None:
    saved = datetime(2026, 3, 28, 23, 0, tzinfo=_LONDON)

    start = next_after_hours_start(saved, AfterHours(time(22, 0), _LONDON))

    assert start == datetime(2026, 3, 29, 22, 0, tzinfo=_LONDON)
    assert start == _utc(2026, 3, 29, 21, 0)


def test_an_account_that_chose_nothing_starts_at_ten_in_the_servers_time_zone() -> None:
    after_hours = server_after_hours()

    assert after_hours.start == DEFAULT_AFTER_HOURS_START == time(22, 0)
    assert after_hours.time_zone.utcoffset(datetime.now()) == datetime.now().astimezone().utcoffset()
