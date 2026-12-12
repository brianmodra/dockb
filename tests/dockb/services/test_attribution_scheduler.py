"""Tests for the dirty list that holds a chapter's model work until after hours."""

import threading
from collections.abc import Callable, Iterator
from datetime import datetime, time, timedelta, timezone
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from dockb.services import attribution_scheduler as scheduler_module
from dockb.services.after_hours import AfterHours
from dockb.services.attribution_scheduler import MAX_SLEEP_SECONDS, AfterHoursScheduler
from dockb.services.mentions_scheduler import MentionsScheduler

_WAIT = 5.0
_NOT_WOKEN = 0.2
_OWNER = "acct-1"
_TEN_PM_UTC = AfterHours(time(22, 0), timezone.utc)
_AFTERNOON = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)
_TONIGHT = datetime(2026, 12, 13, 22, 0, tzinfo=timezone.utc)
_TOMORROW_NIGHT = _TONIGHT + timedelta(days=1)
_SECOND = timedelta(seconds=1)


@pytest.fixture(name="now")
def _now() -> list[datetime]:
    return [_AFTERNOON]


@pytest.fixture(name="settings")
def _settings() -> dict[str, AfterHours]:
    return {_OWNER: _TEN_PM_UTC}


@pytest.fixture(name="scheduler")
def _scheduler(now: list[datetime], settings: dict[str, AfterHours], monkeypatch: pytest.MonkeyPatch) -> AfterHoursScheduler:
    """A scheduler without a worker thread: the test makes each pass itself."""
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    return AfterHoursScheduler(clock=lambda: now[0], after_hours_for=settings.__getitem__)


@pytest.fixture(name="threaded")
def _threaded() -> Iterator[Callable[..., AfterHoursScheduler]]:
    """Build schedulers with a real worker thread, stopped when the test ends."""
    built: list[AfterHoursScheduler] = []

    def build(**options: object) -> AfterHoursScheduler:
        built.append(AfterHoursScheduler(**options))  # type: ignore[arg-type]
        return built[-1]

    yield build
    for scheduler in built:
        scheduler.shutdown()


def test_a_saved_chapter_runs_once_when_that_nights_after_hours_start(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER)

    now[0] = _TONIGHT - _SECOND
    assert scheduler.run_due_chapters() is False
    job.assert_not_called()

    now[0] = _TONIGHT
    assert scheduler.run_due_chapters() is True
    assert scheduler.run_due_chapters() is False
    job.assert_called_once_with()


def test_a_discarded_chapter_never_runs(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER)

    scheduler.discard("c1")
    scheduler.discard("c2")
    now[0] = _TONIGHT

    assert scheduler.run_due_chapters() is False
    job.assert_not_called()


def test_saves_of_one_chapter_merge_into_one_run_of_the_latest_job(scheduler, now) -> None:
    first, second = MagicMock(), MagicMock()
    scheduler.schedule("c1", first, owner=_OWNER)
    now[0] = _TONIGHT - timedelta(hours=1)
    scheduler.schedule("c1", second, owner=_OWNER)

    now[0] = _TONIGHT
    assert scheduler.run_due_chapters() is True

    first.assert_not_called()
    second.assert_called_once_with()


def test_a_chapter_saved_after_the_nights_run_has_started_waits_for_the_next_night(scheduler, now) -> None:
    job = MagicMock()
    now[0] = _TONIGHT + timedelta(minutes=30)
    scheduler.schedule("c1", job, owner=_OWNER)

    now[0] = _TOMORROW_NIGHT - _SECOND
    assert scheduler.run_due_chapters() is False
    now[0] = _TOMORROW_NIGHT
    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_a_save_after_the_start_moves_a_waiting_chapter_to_the_next_night(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER)
    now[0] = _TONIGHT + _SECOND
    scheduler.schedule("c1", job, owner=_OWNER)

    assert scheduler.run_due_chapters() is False
    now[0] = _TOMORROW_NIGHT
    assert scheduler.run_due_chapters() is True


def test_work_left_waiting_through_a_night_runs_whenever_the_server_next_looks(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER)

    now[0] = _TONIGHT + timedelta(hours=10)

    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_each_accounts_own_after_hours_decide_when_its_work_is_due(scheduler, settings, now) -> None:
    settings["acct-2"] = AfterHours(time(22, 0), ZoneInfo("Australia/Brisbane"))
    mine, theirs = MagicMock(), MagicMock()
    scheduler.schedule("c1", mine, owner=_OWNER)
    now[0] = datetime(2026, 12, 13, 6, 0, tzinfo=timezone.utc)
    scheduler.schedule("c2", theirs, owner="acct-2")

    now[0] = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    scheduler.run_due_chapters()

    theirs.assert_called_once_with()
    mine.assert_not_called()


def test_a_changed_setting_applies_to_work_already_waiting(scheduler, settings, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER)

    settings[_OWNER] = AfterHours(time(18, 0), timezone.utc)
    now[0] = datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc)

    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_work_to_run_now_runs_without_waiting_and_leaves_the_others(scheduler) -> None:
    requested, saved = MagicMock(), MagicMock()
    scheduler.run_now("analysis:1", requested)
    scheduler.schedule("c1", saved, owner=_OWNER)

    scheduler.run_due_chapters()

    requested.assert_called_once_with()
    saved.assert_not_called()


def test_a_save_during_a_run_puts_the_chapter_back_on_the_list_for_the_next_night(scheduler, now) -> None:
    follow_up = MagicMock()
    scheduler.schedule("c1", lambda: scheduler.schedule("c1", follow_up, owner=_OWNER), owner=_OWNER)
    now[0] = _TONIGHT
    scheduler.run_due_chapters()
    assert scheduler.run_due_chapters() is False
    follow_up.assert_not_called()

    now[0] = _TOMORROW_NIGHT
    scheduler.run_due_chapters()
    follow_up.assert_called_once_with()


def test_a_failed_job_does_not_stop_the_pass(scheduler) -> None:
    after = MagicMock()
    scheduler.run_now("a1", MagicMock(side_effect=ValueError("boom")))
    scheduler.run_now("a2", after)

    assert scheduler.run_due_chapters() is True
    after.assert_called_once_with()


def test_nothing_runs_while_the_mentions_work_is_busy(now, settings, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    idle = [False]
    scheduler = AfterHoursScheduler(clock=lambda: now[0], after_hours_for=settings.__getitem__, may_run=lambda: idle[0])
    job = MagicMock()
    scheduler.run_now("a1", job)

    assert scheduler.run_due_chapters() is False
    assert scheduler.seconds_to_sleep() == MAX_SLEEP_SECONDS
    job.assert_not_called()

    idle[0] = True
    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_mentions_work_that_starts_during_a_pass_holds_the_next_chapter(now, settings, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    idle = [True]
    scheduler = AfterHoursScheduler(clock=lambda: now[0], after_hours_for=settings.__getitem__, may_run=lambda: idle[0])
    held = MagicMock()
    scheduler.run_now("a1", lambda: idle.__setitem__(0, False))
    scheduler.run_now("a2", held)

    scheduler.run_due_chapters()

    held.assert_not_called()


def test_the_worker_sleeps_until_the_earliest_chapter_is_due_but_never_more_than_an_hour(scheduler, now) -> None:
    assert scheduler.seconds_to_sleep() == MAX_SLEEP_SECONDS == 3600.0
    scheduler.schedule("c1", MagicMock(), owner=_OWNER)
    assert scheduler.seconds_to_sleep() == MAX_SLEEP_SECONDS

    now[0] = _TONIGHT - timedelta(minutes=10)
    assert scheduler.seconds_to_sleep() == 600.0
    now[0] = _TONIGHT + timedelta(minutes=10)
    assert scheduler.seconds_to_sleep() == 0.0


def test_work_to_run_now_leaves_no_time_to_sleep(scheduler) -> None:
    scheduler.run_now("a1", MagicMock())

    assert scheduler.seconds_to_sleep() == 0.0


def test_shutdown_drops_the_list_and_refuses_later_work(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER)
    scheduler.shutdown()
    scheduler.schedule("c2", job, owner=_OWNER)
    scheduler.run_now("a1", job)
    now[0] = _TOMORROW_NIGHT

    assert scheduler.run_due_chapters() is False
    job.assert_not_called()


def test_the_worker_runs_a_saved_chapter_once_after_hours_start(threaded) -> None:
    now = [_AFTERNOON]
    scheduler = threaded(clock=lambda: now[0], after_hours_for=lambda _owner: _TEN_PM_UTC)
    ran = threading.Event()
    scheduler.schedule("c1", ran.set, owner=_OWNER)
    assert not ran.wait(_NOT_WOKEN)

    now[0] = _TONIGHT
    scheduler.wake()

    assert ran.wait(_WAIT)


def test_work_to_run_now_wakes_the_sleeping_worker(threaded) -> None:
    scheduler = threaded(after_hours_for=lambda _owner: _TEN_PM_UTC)
    ran = threading.Event()
    scheduler.schedule("c1", MagicMock(), owner=_OWNER)

    scheduler.run_now("a1", ran.set)

    assert ran.wait(_WAIT)


def test_the_worker_runs_one_job_at_a_time(threaded) -> None:
    scheduler = threaded()
    first_started, release, second_ran = threading.Event(), threading.Event(), threading.Event()

    def first() -> None:
        first_started.set()
        release.wait(_WAIT)

    scheduler.run_now("a1", first)
    assert first_started.wait(_WAIT)
    scheduler.run_now("a2", second_ran.set)

    assert not second_ran.wait(_NOT_WOKEN)
    release.set()
    assert second_ran.wait(_WAIT)


def test_work_to_run_now_runs_when_the_mentions_work_ends(threaded) -> None:
    mentions = MentionsScheduler()
    scheduler = threaded(may_run=mentions.is_idle)
    mentions.on_idle = scheduler.wake
    release, ran = threading.Event(), threading.Event()
    mentions_job = MagicMock()
    mentions_job.run.side_effect = lambda: release.wait(_WAIT)

    mentions.schedule("c1", lambda: mentions_job)
    scheduler.run_now("a1", ran.set)
    assert not ran.wait(_NOT_WOKEN)
    release.set()

    assert ran.wait(_WAIT)
