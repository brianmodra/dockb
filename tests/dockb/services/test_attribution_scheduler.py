"""Tests for the dirty list that delays a chapter's model work."""

import threading
from collections.abc import Callable, Iterator
from unittest.mock import MagicMock

import pytest

from dockb.services import attribution_scheduler as scheduler_module
from dockb.services.attribution_scheduler import DelayedAttributionScheduler
from dockb.services.mentions_scheduler import MentionsScheduler

_WAIT = 5.0
_NOT_WOKEN = 0.2


@pytest.fixture(name="now")
def _now() -> list[float]:
    return [100.0]


@pytest.fixture(name="scheduler")
def _scheduler(now: list[float], monkeypatch: pytest.MonkeyPatch) -> DelayedAttributionScheduler:
    """A scheduler without a worker thread: the test makes each pass itself."""
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    return DelayedAttributionScheduler(clock=lambda: now[0])


@pytest.fixture(name="threaded")
def _threaded() -> Iterator[Callable[..., DelayedAttributionScheduler]]:
    """Build schedulers with a real worker thread, stopped when the test ends."""
    built: list[DelayedAttributionScheduler] = []

    def build(**options: object) -> DelayedAttributionScheduler:
        built.append(DelayedAttributionScheduler(**options))  # type: ignore[arg-type]
        return built[-1]

    yield build
    for scheduler in built:
        scheduler.shutdown()


def test_a_saved_chapter_runs_once_five_minutes_after_its_save(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job)

    now[0] = 399.0
    assert scheduler.run_due_chapters() is False
    job.assert_not_called()

    now[0] = 400.0
    assert scheduler.run_due_chapters() is True
    assert scheduler.run_due_chapters() is False
    job.assert_called_once_with()


def test_a_discarded_chapter_never_runs(scheduler, now) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job)

    scheduler.discard("c1")
    scheduler.discard("c2")
    now[0] = 400.0

    assert scheduler.run_due_chapters() is False
    job.assert_not_called()


def test_each_save_restarts_the_five_minutes_and_replaces_the_job(scheduler, now) -> None:
    first, second = MagicMock(), MagicMock()
    scheduler.schedule("c1", first)
    now[0] = 350.0
    scheduler.schedule("c1", second)

    now[0] = 649.0
    assert scheduler.run_due_chapters() is False
    now[0] = 650.0
    assert scheduler.run_due_chapters() is True

    first.assert_not_called()
    second.assert_called_once_with()


def test_a_ready_chapter_runs_without_waiting_and_leaves_the_others(scheduler) -> None:
    left, still_open = MagicMock(), MagicMock()
    scheduler.schedule("c1", left)
    scheduler.schedule("c2", still_open)

    scheduler.mark_ready("c1")
    scheduler.run_due_chapters()

    left.assert_called_once_with()
    still_open.assert_not_called()


def test_a_save_makes_a_ready_chapter_wait_again(scheduler) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job)
    scheduler.mark_ready("c1")
    scheduler.schedule("c1", job)

    assert scheduler.run_due_chapters() is False
    job.assert_not_called()


def test_marking_a_chapter_that_is_not_on_the_list_adds_nothing(scheduler) -> None:
    scheduler.mark_ready("c1")

    assert scheduler.run_due_chapters() is False


def test_a_save_during_a_run_puts_the_chapter_back_on_the_list(scheduler) -> None:
    follow_up = MagicMock()
    scheduler.schedule("c1", lambda: scheduler.schedule("c1", follow_up))
    scheduler.mark_ready("c1")
    scheduler.run_due_chapters()
    follow_up.assert_not_called()

    scheduler.mark_ready("c1")
    scheduler.run_due_chapters()
    follow_up.assert_called_once_with()


def test_a_failed_job_does_not_stop_the_pass(scheduler) -> None:
    after = MagicMock()
    scheduler.schedule("c1", MagicMock(side_effect=ValueError("boom")))
    scheduler.schedule("c2", after)
    scheduler.mark_ready("c1")
    scheduler.mark_ready("c2")

    assert scheduler.run_due_chapters() is True
    after.assert_called_once_with()


def test_nothing_runs_while_the_mentions_work_is_busy(now, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    idle = [False]
    scheduler = DelayedAttributionScheduler(clock=lambda: now[0], may_run=lambda: idle[0])
    job = MagicMock()
    scheduler.schedule("c1", job)
    scheduler.mark_ready("c1")

    assert scheduler.run_due_chapters() is False
    assert scheduler.seconds_to_sleep() == 300.0
    job.assert_not_called()

    idle[0] = True
    assert scheduler.run_due_chapters() is True
    job.assert_called_once_with()


def test_mentions_work_that_starts_during_a_pass_holds_the_next_chapter(now, monkeypatch) -> None:
    monkeypatch.setattr(scheduler_module, "start_thread", lambda worker: None)
    idle = [True]
    scheduler = DelayedAttributionScheduler(clock=lambda: now[0], may_run=lambda: idle[0])
    held = MagicMock()
    scheduler.schedule("c1", lambda: idle.__setitem__(0, False))
    scheduler.schedule("c2", held)
    scheduler.mark_ready("c1")
    scheduler.mark_ready("c2")

    scheduler.run_due_chapters()

    held.assert_not_called()


def test_the_worker_sleeps_until_the_earliest_chapter_is_due(scheduler, now) -> None:
    assert scheduler.seconds_to_sleep() == 300.0
    scheduler.schedule("c1", MagicMock())
    now[0] = 200.0
    scheduler.schedule("c2", MagicMock())

    assert scheduler.seconds_to_sleep() == 200.0
    now[0] = 1000.0
    assert scheduler.seconds_to_sleep() == 0.0


def test_a_ready_chapter_leaves_no_time_to_sleep(scheduler) -> None:
    scheduler.schedule("c1", MagicMock())
    scheduler.mark_ready("c1")

    assert scheduler.seconds_to_sleep() == 0.0


def test_shutdown_drops_the_list_and_refuses_later_saves(scheduler) -> None:
    job = MagicMock()
    scheduler.schedule("c1", job)
    scheduler.shutdown()
    scheduler.schedule("c2", job)
    scheduler.mark_ready("c1")
    scheduler.mark_ready("c2")

    assert scheduler.run_due_chapters() is False
    job.assert_not_called()


def test_the_worker_runs_a_chapter_when_its_delay_passes(threaded) -> None:
    ran = threading.Event()

    threaded(delay=0.05).schedule("c1", ran.set)

    assert ran.wait(_WAIT)


def test_marking_a_chapter_ready_wakes_the_sleeping_worker(threaded) -> None:
    scheduler = threaded()
    ran = threading.Event()
    scheduler.schedule("c1", ran.set)
    assert not ran.wait(_NOT_WOKEN)

    scheduler.mark_ready("c1")

    assert ran.wait(_WAIT)


def test_the_worker_runs_one_chapter_at_a_time(threaded) -> None:
    scheduler = threaded()
    first_started, release, second_ran = threading.Event(), threading.Event(), threading.Event()

    def first() -> None:
        first_started.set()
        release.wait(_WAIT)

    scheduler.schedule("c1", first)
    scheduler.mark_ready("c1")
    assert first_started.wait(_WAIT)
    scheduler.schedule("c2", second_ran.set)
    scheduler.mark_ready("c2")

    assert not second_ran.wait(_NOT_WOKEN)
    release.set()
    assert second_ran.wait(_WAIT)


def test_a_ready_chapter_runs_when_the_mentions_work_ends(threaded) -> None:
    mentions = MentionsScheduler()
    scheduler = threaded(may_run=mentions.is_idle)
    mentions.on_idle = scheduler.wake
    release, ran = threading.Event(), threading.Event()
    mentions_job = MagicMock()
    mentions_job.run.side_effect = lambda: release.wait(_WAIT)

    mentions.schedule("c1", lambda: mentions_job)
    scheduler.schedule("c1", ran.set)
    scheduler.mark_ready("c1")
    assert not ran.wait(_NOT_WOKEN)
    release.set()

    assert ran.wait(_WAIT)
