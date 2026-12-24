"""Tests for the dirty list that holds a chapter's model work until after hours."""

import threading
from collections.abc import Callable, Iterator
from datetime import datetime, time, timedelta, timezone
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest

from dockb.infrastructure.accounts.pending_work import CHAPTER_ATTRIBUTION, DOCUMENT_JUDGE, PendingWork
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
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    now[0] = _TONIGHT - _SECOND
    assert scheduler.run_due_chapters() is False
    job.assert_not_called()

    now[0] = _TONIGHT
    assert scheduler.run_due_chapters() is True
    assert scheduler.run_due_chapters() is False
    job.assert_called_once_with()


def test_a_discarded_chapter_never_runs(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    scheduler.discard("c1")
    scheduler.discard("c2")
    now[0] = _TONIGHT

    assert scheduler.run_due_chapters() is False
    job.assert_not_called()


def test_saves_of_one_chapter_merge_into_one_run_of_the_latest_job(scheduler, now) -> None:
    first, second = MagicMock(), MagicMock()
    scheduler.schedule("c1", first, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = _TONIGHT - timedelta(hours=1)
    scheduler.schedule("c1", second, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    now[0] = _TONIGHT
    assert scheduler.run_due_chapters() is True

    first.assert_not_called()
    second.assert_called_once_with()


def test_a_chapter_saved_after_the_nights_run_has_started_waits_for_the_next_night(scheduler, now) -> None:
    job = MagicMock()
    now[0] = _TONIGHT + timedelta(minutes=30)
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    now[0] = _TOMORROW_NIGHT - _SECOND
    assert scheduler.run_due_chapters() is False
    now[0] = _TOMORROW_NIGHT
    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_a_save_after_the_start_moves_a_waiting_chapter_to_the_next_night(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = _TONIGHT + _SECOND
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    assert scheduler.run_due_chapters() is False
    now[0] = _TOMORROW_NIGHT
    assert scheduler.run_due_chapters() is True


def test_work_left_waiting_through_a_night_runs_whenever_the_server_next_looks(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    now[0] = _TONIGHT + timedelta(hours=10)

    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_each_accounts_own_after_hours_decide_when_its_work_is_due(scheduler, settings, now) -> None:
    settings["acct-2"] = AfterHours(time(22, 0), ZoneInfo("Australia/Brisbane"))
    mine, theirs = MagicMock(), MagicMock()
    scheduler.schedule("c1", mine, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = datetime(2026, 12, 13, 6, 0, tzinfo=timezone.utc)
    scheduler.schedule("c2", theirs, owner="acct-2", kind=CHAPTER_ATTRIBUTION)

    now[0] = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    scheduler.run_due_chapters()

    theirs.assert_called_once_with()
    mine.assert_not_called()


def test_a_changed_setting_applies_to_work_already_waiting(scheduler, settings, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    settings[_OWNER] = AfterHours(time(18, 0), timezone.utc)
    now[0] = datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc)

    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_work_to_run_now_runs_without_waiting_and_leaves_the_others(scheduler) -> None:
    requested, saved = MagicMock(), MagicMock()
    scheduler.run_now("analysis:1", requested)
    scheduler.schedule("c1", saved, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    scheduler.run_due_chapters()

    requested.assert_called_once_with()
    saved.assert_not_called()


def test_a_save_during_a_run_puts_the_chapter_back_on_the_list_for_the_next_night(scheduler, now) -> None:
    follow_up = MagicMock()
    scheduler.schedule(
        "c1",
        lambda: scheduler.schedule("c1", follow_up, owner=_OWNER, kind=CHAPTER_ATTRIBUTION),
        owner=_OWNER,
        kind=CHAPTER_ATTRIBUTION,
    )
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
    scheduler.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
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
    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    scheduler.shutdown()
    scheduler.schedule("c2", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    scheduler.run_now("a1", job)
    now[0] = _TOMORROW_NIGHT

    assert scheduler.run_due_chapters() is False
    job.assert_not_called()


def test_the_worker_runs_a_saved_chapter_once_after_hours_start(threaded) -> None:
    now = [_AFTERNOON]
    scheduler = threaded(clock=lambda: now[0], after_hours_for=lambda _owner: _TEN_PM_UTC)
    ran = threading.Event()
    scheduler.schedule("c1", ran.set, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    assert not ran.wait(_NOT_WOKEN)

    now[0] = _TONIGHT
    scheduler.wake()

    assert ran.wait(_WAIT)


def test_work_to_run_now_wakes_the_sleeping_worker(threaded) -> None:
    scheduler = threaded(after_hours_for=lambda _owner: _TEN_PM_UTC)
    ran = threading.Event()
    scheduler.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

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


class _RecordingStore:
    """A pending-work store that keeps its rows in a dict and records every call."""

    def __init__(self, *, fail: bool = False) -> None:
        self.rows: dict[str, PendingWork] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail = fail

    def put_pending_work(self, work: PendingWork) -> None:
        self.calls.append(("put", work.key))
        if self.fail:
            raise OSError("disk full")
        self.rows[work.key] = work

    def delete_pending_work(self, key: str) -> None:
        self.calls.append(("delete", key))
        self.rows.pop(key, None)


@pytest.fixture(name="store")
def _store() -> _RecordingStore:
    return _RecordingStore()


@pytest.fixture(name="stored")
def _stored(now, settings, store, monkeypatch) -> AfterHoursScheduler:
    """A scheduler without a worker thread that keeps its list in *store*."""
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    return AfterHoursScheduler(clock=lambda: now[0], after_hours_for=settings.__getitem__, store=store)


def test_saved_work_is_stored_with_what_rebuilds_it(stored, store) -> None:
    stored.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    stored.schedule("k1", MagicMock(), owner=_OWNER, kind=DOCUMENT_JUDGE, document_id="d1")

    assert store.rows == {
        "c1": PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=_AFTERNOON),
        "k1": PendingWork(key="k1", kind=DOCUMENT_JUDGE, owner=_OWNER, saved_at=_AFTERNOON, document_id="d1"),
    }


def test_a_later_save_replaces_the_stored_row(stored, store, now) -> None:
    stored.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = _AFTERNOON + timedelta(hours=1)
    stored.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    assert store.rows["c1"].saved_at == _AFTERNOON + timedelta(hours=1)


@pytest.mark.parametrize("failure", [None, RuntimeError("model down")])
def test_a_jobs_row_stays_until_the_job_has_finished_or_failed(failure: Exception | None, stored, store, now) -> None:
    rows_while_running: list[set[str]] = []

    def job() -> None:
        rows_while_running.append(set(store.rows))
        if failure is not None:
            raise failure

    stored.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = _TONIGHT

    stored.run_due_chapters()

    assert rows_while_running == [{"c1"}]
    assert not store.rows


def test_a_job_the_server_did_not_live_to_finish_keeps_its_row(stored, store, now) -> None:
    def job() -> None:
        raise SystemExit

    stored.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = _TONIGHT

    with pytest.raises(SystemExit):
        stored.run_due_chapters()

    assert set(store.rows) == {"c1"}


def test_a_save_and_a_shutdown_during_a_run_keep_the_new_row(stored, store, now) -> None:
    def job() -> None:
        stored.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
        stored.shutdown()

    stored.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = _TONIGHT

    stored.run_due_chapters()

    assert store.rows["c1"].saved_at == _TONIGHT


def test_a_save_during_its_own_run_keeps_the_new_row(stored, store, now) -> None:
    stored.schedule(
        "c1",
        lambda: stored.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION),
        owner=_OWNER,
        kind=CHAPTER_ATTRIBUTION,
    )
    now[0] = _TONIGHT

    stored.run_due_chapters()

    assert store.rows["c1"].saved_at == _TONIGHT


def test_discarded_work_loses_its_row(stored, store) -> None:
    stored.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    stored.discard("c1")

    assert not store.rows


def test_work_to_run_now_is_never_stored(stored, store) -> None:
    stored.run_now("analysis:1", MagicMock())
    stored.run_due_chapters()

    assert not store.calls


def test_restored_work_waits_for_the_night_after_its_stored_save_and_is_not_written_again(stored, store) -> None:
    job = MagicMock()
    yesterday = _AFTERNOON - timedelta(days=1)

    stored.restore(PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=yesterday), job)

    assert not store.calls
    assert stored.run_due_chapters() is True
    job.assert_called_once_with()
    assert store.calls == [("delete", "c1")]


def test_restored_work_saved_today_still_waits_for_tonight(stored, now) -> None:
    job = MagicMock()

    stored.restore(PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=_AFTERNOON), job)

    assert stored.run_due_chapters() is False
    now[0] = _TONIGHT
    assert stored.run_due_chapters() is True


def test_shutdown_keeps_the_stored_rows_for_the_next_start(stored, store) -> None:
    stored.schedule("c1", MagicMock(), owner=_OWNER, kind=CHAPTER_ATTRIBUTION)

    stored.shutdown()

    assert set(store.rows) == {"c1"}


def test_work_that_cannot_be_stored_still_waits_in_memory(now, settings, monkeypatch, caplog) -> None:
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    scheduler = AfterHoursScheduler(clock=lambda: now[0], after_hours_for=settings.__getitem__, store=_RecordingStore(fail=True))
    job = MagicMock()

    scheduler.schedule("c1", job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    now[0] = _TONIGHT

    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()
    assert "c1" in caplog.text


def test_discarding_work_with_no_entry_in_memory_still_removes_its_stored_row(stored, store) -> None:
    store.rows["c1"] = PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=_AFTERNOON)

    stored.discard("c1")

    assert not store.rows
