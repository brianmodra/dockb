"""Tests for the usage report, over a real account store."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from itertools import combinations
from zoneinfo import ZoneInfo

import pytest

from dockb.infrastructure.accounts.model_usage import ModelUsage, TokenCounts, UsageCounts, UsagePurpose, UsageSelection
from dockb.infrastructure.accounts.store import AccountStore
from dockb.services.usage_report import InvalidReportError, ReportAccount, UsageGrouping, UsageReportRow, UsageReportService

_G = UsageGrouping
_START = datetime(2026, 1, 1, tzinfo=timezone.utc)
_END = datetime(2027, 1, 1, tzinfo=timezone.utc)
_YEAR = UsageSelection(start=_START, end=_END)
_NOON = datetime(2026, 6, 15, 12, tzinfo=timezone.utc)
_TOKENS = TokenCounts(100, 40, 10, 3)


@pytest.fixture(name="store")
def _store(tmp_path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


@pytest.fixture(name="service")
def _service(store: AccountStore) -> UsageReportService:
    return UsageReportService(store)


def _account(store: AccountStore, username: str) -> str:
    store.create_user(username, email=f"{username}@example.com", display_name=username)
    user = store.get_user(username)
    assert user is not None
    return str(user["id"])


def _call(  # pylint: disable=too-many-arguments
    store: AccountStore,
    account_id: str = "acct-1",
    *,
    at: datetime = _NOON,
    purpose: UsagePurpose = UsagePurpose.CHAT,
    model: str = "gpt-5.4",
    service_tier: str = "default",
    tokens: TokenCounts | None = _TOKENS,
) -> None:
    store.add_model_usage(
        ModelUsage(occurred_at=at, account_id=account_id, purpose=purpose, model=model, service_tier=service_tier, tokens=tokens)
    )


def _calls(count: int) -> UsageCounts:
    return UsageCounts(count, 0, 100 * count, 40 * count, 10 * count, 3 * count)


def test_the_total_adds_up_every_count_and_a_timeout_adds_no_tokens(store: AccountStore, service: UsageReportService) -> None:
    _call(store, tokens=TokenCounts(1000, 200, 30, 4))
    _call(store, tokens=TokenCounts(5, 0, 6, 1))
    _call(store, tokens=None)

    report = service.report(_YEAR, [])

    assert report.total == UsageCounts(calls=3, timed_out=1, input_tokens=1005, cached_tokens=200, output_tokens=36, reasoning_tokens=5)
    assert not report.rows


@pytest.mark.parametrize("group_by", [[], [_G.ACCOUNT], [_G.PURPOSE, _G.DAY]])
def test_a_period_without_usage_has_no_rows_and_a_total_of_zero(service: UsageReportService, group_by: list[UsageGrouping]) -> None:
    report = service.report(_YEAR, group_by, timezone.utc)

    assert (report.rows, report.total) == ([], UsageCounts())


def test_a_group_whose_calls_all_timed_out_still_has_a_row(store: AccountStore, service: UsageReportService) -> None:
    _call(store, tokens=None)

    assert service.report(_YEAR, [_G.MODEL]).rows == [UsageReportRow(UsageCounts(calls=1, timed_out=1), model="gpt-5.4")]


def test_the_start_is_included_and_the_end_is_not(store: AccountStore, service: UsageReportService) -> None:
    end = _NOON + timedelta(hours=1)
    just_under = timedelta(milliseconds=1)
    for at in (_NOON - just_under, _NOON, end - just_under, end):
        _call(store, at=at)

    first, second = (service.report(UsageSelection(start, start + timedelta(hours=1)), []).total.calls for start in (_NOON, end))

    assert (first, second) == (2, 1)


def test_a_period_given_in_another_zone_covers_the_same_instants(store: AccountStore, service: UsageReportService) -> None:
    _call(store)
    brisbane = ZoneInfo("Australia/Brisbane")

    selection = UsageSelection(_NOON.astimezone(brisbane), (_NOON + timedelta(minutes=1)).astimezone(brisbane))

    assert service.report(selection, []).total.calls == 1


@pytest.mark.parametrize(
    ("account_ids", "purposes", "calls"),
    [
        ((), (), 6),
        (("a",), (), 2),
        (("a", "b"), (), 4),
        ((), (UsagePurpose.CHAT,), 3),
        (("a", "b"), (UsagePurpose.CHAT,), 2),
        (("a", "b"), (UsagePurpose.CHAT, UsagePurpose.POV), 4),
        (("a",), (UsagePurpose.PRONOUNS,), 0),
        (("nobody",), (), 0),
        (("a' OR '1'='1",), (), 0),
    ],
)
def test_filters_combine_with_and_and_their_values_with_or(
    store: AccountStore, service: UsageReportService, account_ids: tuple[str, ...], purposes: tuple[UsagePurpose, ...], calls: int
) -> None:
    for account_id in ("a", "b", "c"):
        for purpose in (UsagePurpose.CHAT, UsagePurpose.POV):
            _call(store, account_id, purpose=purpose)

    report = service.report(UsageSelection(_START, _END, account_ids, purposes), [_G.ACCOUNT])

    assert report.total == _calls(calls)
    assert sum(row.counts.calls for row in report.rows) == calls


def test_rows_name_their_group_and_are_ordered_by_username_purpose_and_model(store: AccountStore, service: UsageReportService) -> None:
    zoe, adam = _account(store, "zoe"), _account(store, "adam")
    _call(store, zoe)
    _call(store, adam, purpose=UsagePurpose.POV)
    _call(store, adam, model="gpt-6")
    _call(store, adam)
    _call(store, adam)

    assert service.report(_YEAR, [_G.MODEL, _G.PURPOSE, _G.ACCOUNT]).rows == [
        UsageReportRow(_calls(2), account_id=adam, username="adam", purpose="chat", model="gpt-5.4"),
        UsageReportRow(_calls(1), account_id=adam, username="adam", purpose="chat", model="gpt-6"),
        UsageReportRow(_calls(1), account_id=adam, username="adam", purpose="pov", model="gpt-5.4"),
        UsageReportRow(_calls(1), account_id=zoe, username="zoe", purpose="chat", model="gpt-5.4"),
    ]


def test_each_tier_of_a_model_has_a_row_with_only_its_own_tokens(store: AccountStore, service: UsageReportService) -> None:
    _call(store, model="gpt-6", service_tier="default")
    _call(store, service_tier="flex", tokens=TokenCounts(7, 5, 3, 1))
    _call(store, service_tier="default")
    _call(store, service_tier="default")
    _call(store, service_tier="auto", tokens=None)

    assert service.report(_YEAR, [_G.TIER, _G.MODEL]).rows == [
        UsageReportRow(UsageCounts(calls=1, timed_out=1), model="gpt-5.4", service_tier="auto"),
        UsageReportRow(_calls(2), model="gpt-5.4", service_tier="default"),
        UsageReportRow(UsageCounts(1, 0, 7, 5, 3, 1), model="gpt-5.4", service_tier="flex"),
        UsageReportRow(_calls(1), model="gpt-6", service_tier="default"),
    ]


def test_tiers_are_added_together_unless_the_report_is_grouped_by_them(store: AccountStore, service: UsageReportService) -> None:
    _call(store, service_tier="flex")
    _call(store, service_tier="default")

    assert service.report(_YEAR, [_G.MODEL]).rows == [UsageReportRow(_calls(2), model="gpt-5.4")]


def test_a_soft_deleted_account_keeps_its_name_and_erased_ones_come_last_and_apart(
    store: AccountStore, service: UsageReportService
) -> None:
    zoe = _account(store, "zoe")
    store.soft_delete_user("zoe")
    for account_id in ("erased-2", "erased-1", zoe):
        _call(store, account_id)

    rows = service.report(_YEAR, [_G.ACCOUNT]).rows

    assert [(row.account_id, row.username) for row in rows] == [(zoe, "zoe"), ("erased-1", None), ("erased-2", None)]


def _times(service: UsageReportService, grouping: UsageGrouping, zone: str) -> list[tuple[str | None, int]]:
    return [(row.time, row.counts.calls) for row in service.report(_YEAR, [grouping], ZoneInfo(zone)).rows]


def test_a_day_and_a_month_begin_at_local_midnight(store: AccountStore, service: UsageReportService) -> None:
    midnight_in_brisbane = datetime(2026, 5, 31, 14, tzinfo=timezone.utc)
    _call(store, at=midnight_in_brisbane - timedelta(milliseconds=1))
    _call(store, at=midnight_in_brisbane)

    assert _times(service, _G.DAY, "Australia/Brisbane") == [("2026-05-31", 1), ("2026-06-01", 1)]
    assert _times(service, _G.MONTH, "Australia/Brisbane") == [("2026-05", 1), ("2026-06", 1)]
    assert _times(service, _G.DAY, "UTC") == [("2026-05-31", 2)]


@pytest.mark.parametrize(("zone", "offset", "minutes"), [("Asia/Kolkata", "+05:30", 30), ("Asia/Kathmandu", "+05:45", 15)])
def test_an_hour_begins_on_the_local_hour_where_the_offset_is_not_whole_hours(
    store: AccountStore, service: UsageReportService, zone: str, offset: str, minutes: int
) -> None:
    turn_of_the_hour = datetime(2026, 6, 15, 3, minutes, tzinfo=timezone.utc)
    _call(store, at=turn_of_the_hour - timedelta(milliseconds=1))
    _call(store, at=turn_of_the_hour)

    assert _times(service, _G.HOUR, zone) == [(f"2026-06-15T08:00{offset}", 1), (f"2026-06-15T09:00{offset}", 1)]


def test_the_hour_that_repeats_when_the_clocks_go_back_is_two_rows_in_the_order_they_happened(
    store: AccountStore, service: UsageReportService
) -> None:
    before_the_change = datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc)
    _call(store, at=before_the_change)
    _call(store, at=before_the_change + timedelta(hours=1))

    assert _times(service, _G.HOUR, "Europe/London") == [("2026-10-25T01:00+01:00", 1), ("2026-10-25T01:00+00:00", 1)]
    assert _times(service, _G.DAY, "Europe/London") == [("2026-10-25", 2)]


def test_time_comes_first_in_the_order_of_rows(store: AccountStore, service: UsageReportService) -> None:
    for at in (_NOON + timedelta(days=1), _NOON):
        for purpose in (UsagePurpose.POV, UsagePurpose.CHAT):
            _call(store, at=at, purpose=purpose)

    rows = service.report(_YEAR, [_G.PURPOSE, _G.DAY], timezone.utc).rows

    assert [(row.time, row.purpose) for row in rows] == [
        ("2026-06-15", "chat"),
        ("2026-06-15", "pov"),
        ("2026-06-16", "chat"),
        ("2026-06-16", "pov"),
    ]


_WHO = [_G.ACCOUNT, _G.PURPOSE, _G.MODEL, _G.TIER]


@pytest.mark.parametrize("time", [[], [_G.HOUR], [_G.DAY], [_G.MONTH]])
@pytest.mark.parametrize("who", [list(some) for size in range(len(_WHO) + 1) for some in combinations(_WHO, size)])
def test_the_rows_of_every_grouping_add_up_to_the_same_total(
    store: AccountStore, service: UsageReportService, who: list[UsageGrouping], time: list[UsageGrouping]
) -> None:
    for number in range(24):
        _call(
            store,
            f"acct-{number % 3}",
            at=_NOON + timedelta(days=11 * (number % 5), minutes=20 * number),
            purpose=list(UsagePurpose)[number % 5],
            model=f"gpt-{number % 2}",
            service_tier=("default", "flex", "auto")[number % 4 % 3],
            tokens=None if number % 7 == 0 else TokenCounts(number, 1, 2, 1),
        )
    ungrouped = service.report(_YEAR, []).total

    report = service.report(_YEAR, who + time, ZoneInfo("Australia/Brisbane"))

    assert report.total == ungrouped
    assert ungrouped.calls == 24
    if who or time:
        assert sum((row.counts for row in report.rows), UsageCounts()) == ungrouped
        groups = [(row.account_id, row.purpose, row.model, row.service_tier, row.time) for row in report.rows]
        assert len(set(groups)) == len(groups)


def test_two_units_of_time_are_refused(service: UsageReportService) -> None:
    with pytest.raises(InvalidReportError, match="hour, day or month"):
        service.report(_YEAR, [_G.DAY, _G.MONTH], timezone.utc)


@pytest.mark.parametrize("grouping", [_G.HOUR, _G.DAY, _G.MONTH])
def test_grouping_by_time_without_a_zone_is_refused(service: UsageReportService, grouping: UsageGrouping) -> None:
    with pytest.raises(InvalidReportError, match="time_zone"):
        service.report(_YEAR, [grouping])


def test_the_accounts_to_choose_from_are_every_one_by_username(store: AccountStore, service: UsageReportService) -> None:
    zoe, adam = _account(store, "zoe"), _account(store, "adam")
    store.soft_delete_user("adam")
    store.block_user("zoe")
    _call(store, "erased")

    assert service.accounts() == [ReportAccount(adam, "adam", deleted=True), ReportAccount(zoe, "zoe", deleted=False)]
