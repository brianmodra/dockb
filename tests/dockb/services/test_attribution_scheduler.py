"""Tests for delayed structured-attribution scheduling."""

from unittest.mock import MagicMock

from dockb.services.attribution_scheduler import DelayedAttributionScheduler


class _Timer:  # pylint: disable=too-few-public-methods
    def __init__(self, delay: float, callback: object) -> None:
        self.delay = delay
        self.callback = callback
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True


def _scheduler(now: list[float], timers: list[_Timer]) -> DelayedAttributionScheduler:
    def start_timer(delay: float, callback: object) -> _Timer:
        timer = _Timer(delay, callback)
        timers.append(timer)
        return timer

    return DelayedAttributionScheduler(clock=lambda: now[0], start_timer=start_timer)


def test_a_trigger_sets_a_twenty_second_deadline_and_runs_once_when_due() -> None:
    now = [100.0]
    timers: list[_Timer] = []
    scheduler = _scheduler(now, timers)
    job = MagicMock()

    scheduler.schedule("c1", job)

    assert scheduler.deadline("c1") == 120.0
    assert len(timers) == 1
    assert timers[0].delay == 20.0
    assert timers[0].started
    timers[0].callback()

    job.assert_called_once_with()
    assert scheduler.deadline("c1") is None


def test_a_second_trigger_refreshes_the_deadline_and_cancels_the_first_timer() -> None:
    now = [100.0]
    timers: list[_Timer] = []
    scheduler = _scheduler(now, timers)
    first = MagicMock()
    second = MagicMock()

    scheduler.schedule("c1", first)
    now[0] = 130.0
    scheduler.schedule("c1", second)

    assert timers[0].cancelled
    assert scheduler.deadline("c1") == 150.0
    assert len(timers) == 2
    assert timers[1].delay == 20.0

    timers[0].callback()
    first.assert_not_called()

    timers[1].callback()
    second.assert_called_once_with()
    assert scheduler.deadline("c1") is None


def test_distinct_chapters_have_independent_deadlines() -> None:
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    first = MagicMock()
    second = MagicMock()

    scheduler.schedule("c1", first)
    scheduler.schedule("c2", second)

    assert scheduler.deadline("c1") == 20.0
    assert scheduler.deadline("c2") == 20.0
    timers[0].callback()
    timers[1].callback()
    first.assert_called_once_with()
    second.assert_called_once_with()


def test_shutdown_cancels_every_pending_deadline() -> None:
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    job = MagicMock()

    scheduler.schedule("c1", job)
    scheduler.shutdown()

    assert timers[0].cancelled
    assert scheduler.deadline("c1") is None
    timers[0].callback()
    job.assert_not_called()


def test_a_failed_job_leaves_the_chapter_slot_free(monkeypatch) -> None:  # pylint: disable=unused-argument
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    job = MagicMock(side_effect=ValueError("boom"))

    scheduler.schedule("c1", job)
    timers[0].callback()

    assert scheduler.deadline("c1") is None
    scheduler.schedule("c1", job)
    assert scheduler.deadline("c1") == 20.0


def test_a_timer_firing_while_its_chapter_runs_waits_for_that_run_to_finish() -> None:
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    events: list[str] = []

    def first() -> None:
        events.append("first started")
        scheduler.schedule("c1", lambda: events.append("second"))
        timers[-1].callback()
        events.append("first finished")

    scheduler.schedule("c1", first)
    timers[0].callback()

    assert events == ["first started", "first finished", "second"]


def test_only_the_freshest_waiting_run_follows_the_running_one() -> None:
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    events: list[str] = []

    def first() -> None:
        for name in ("second", "third"):
            scheduler.schedule("c1", lambda name=name: events.append(name))
            timers[-1].callback()

    scheduler.schedule("c1", first)
    timers[0].callback()

    assert events == ["third"]


def test_a_waiting_run_follows_a_failed_run() -> None:
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    follow_up = MagicMock()

    def failing() -> None:
        scheduler.schedule("c1", follow_up)
        timers[-1].callback()
        raise ValueError("boom")

    scheduler.schedule("c1", failing)
    timers[0].callback()

    follow_up.assert_called_once_with()


def test_another_chapter_is_not_held_back_by_a_running_chapter() -> None:
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    events: list[str] = []

    def first() -> None:
        scheduler.schedule("c2", lambda: events.append("c2"))
        timers[-1].callback()
        events.append("c1 finished")

    scheduler.schedule("c1", first)
    timers[0].callback()

    assert events == ["c2", "c1 finished"]


def test_shutdown_drops_a_held_job() -> None:
    timers: list[_Timer] = []
    scheduler = _scheduler([0.0], timers)
    held = MagicMock()

    def first() -> None:
        scheduler.schedule("c1", held)
        timers[-1].callback()
        scheduler.shutdown()

    scheduler.schedule("c1", first)
    timers[0].callback()

    held.assert_not_called()
