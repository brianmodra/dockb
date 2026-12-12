"""Tests for working out when an account's after hours next start."""

from datetime import datetime, time, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from dockb.services.after_hours import (
    DEFAULT_AFTER_HOURS_START,
    AccountAfterHours,
    AfterHours,
    after_hours_from_settings,
    next_after_hours_start,
    parse_after_hours_start,
    parse_time_zone,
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


@pytest.mark.parametrize(
    ("text", "expected"),
    [("22:00", time(22, 0)), ("07:05", time(7, 5)), ("00:00", time(0, 0)), ("23:59", time(23, 59))],
)
def test_a_start_is_read_as_a_24_hour_time(text: str, expected: time) -> None:
    assert parse_after_hours_start(text) == expected


@pytest.mark.parametrize("text", ["24:00", "7:00", "22:00:00", "22:60", "", "ab:cd", "10pm", " 22:00"])
def test_a_start_that_is_not_hh_mm_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_after_hours_start(text)


def test_a_time_zone_is_read_by_its_iana_name() -> None:
    assert parse_time_zone("Australia/Brisbane") == _BRISBANE


@pytest.mark.parametrize("name", ["Mars/Olympus", "", "../../etc/passwd", "/etc/localtime"])
def test_a_time_zone_the_system_does_not_know_is_refused(name: str) -> None:
    with pytest.raises(ValueError):
        parse_time_zone(name)


def test_stored_settings_give_the_accounts_after_hours() -> None:
    assert after_hours_from_settings("21:30", "Australia/Brisbane") == AfterHours(time(21, 30), _BRISBANE)


@pytest.mark.parametrize(("start", "zone"), [(None, None), ("garbage", "Mars/Olympus")])
def test_unset_or_unreadable_settings_take_the_server_default(start: str | None, zone: str | None) -> None:
    assert after_hours_from_settings(start, zone) == server_after_hours()


def test_an_unset_time_zone_keeps_a_chosen_start() -> None:
    assert after_hours_from_settings("21:30", None) == AfterHours(time(21, 30), server_after_hours().time_zone)


class _Store:
    def __init__(self, users: dict[str, str], states: dict[str, dict[str, Any]]) -> None:
        self.users = users
        self.states = states

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        username = self.users.get(user_id)
        return None if username is None else {"id": user_id, "username": username}

    def get_app_state(self, username: str) -> dict[str, Any] | None:
        return self.states.get(username)


def test_an_accounts_after_hours_are_read_from_its_app_state_by_account_id() -> None:
    store = _Store({"acct-1": "abby"}, {"abby": {"after_hours_start": "21:30", "time_zone": "Australia/Brisbane"}})

    assert AccountAfterHours(store)("acct-1") == AfterHours(time(21, 30), _BRISBANE)


@pytest.mark.parametrize("owner", ["acct-unknown", "acct-2"])
def test_an_account_with_no_settings_takes_the_server_default(owner: str) -> None:
    store = _Store({"acct-2": "bob"}, {})

    assert AccountAfterHours(store)(owner) == server_after_hours()
