"""Delayed whole-chapter structured attribution scheduling."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from time import monotonic
from typing import Protocol

logger = logging.getLogger(__name__)

AttributionJobFactory = Callable[[], None]


class _Timer(Protocol):  # pylint: disable=too-few-public-methods
    def start(self) -> None:
        """Start the countdown."""

    def cancel(self) -> None:
        """Stop the countdown."""


TimerFactory = Callable[[float, Callable[[], None]], _Timer]


def _make_timer(delay: float, callback: Callable[[], None]) -> _Timer:
    timer = threading.Timer(delay, callback)
    timer.daemon = True
    return timer


@dataclass
class _Pending:
    deadline: float
    make_job: AttributionJobFactory
    timer: _Timer
    token: int


class DelayedAttributionScheduler:  # pylint: disable=too-few-public-methods
    """Coalesce chapter attribution deadlines in process memory.

    Each chapter has at most one pending timer. A new trigger cancels its
    predecessor and starts a fresh one-minute countdown, so an editing burst
    evaluates the chapter once, one minute after its last trigger. Nothing is
    written to disk; a restart clears every pending deadline.
    """

    def __init__(
        self,
        *,
        delay: float = 60.0,
        clock: Callable[[], float] = monotonic,
        start_timer: TimerFactory = _make_timer,
    ) -> None:
        self._delay = delay
        self._clock = clock
        self._start_timer = start_timer
        self._pending: dict[str, _Pending] = {}
        self._guard = threading.Lock()
        self._token = 0

    def schedule(self, chapter_id: str, make_job: AttributionJobFactory) -> None:
        """Set or refresh the deadline for *chapter_id*."""
        deadline = self._clock() + self._delay
        with self._guard:
            self._token += 1
            token = self._token
            previous = self._pending.get(chapter_id)
            if previous is not None:
                previous.timer.cancel()
            timer = self._start_timer(self._delay, partial(self._fire, chapter_id, token))
            self._pending[chapter_id] = _Pending(deadline, make_job, timer, token)
        timer.start()

    def deadline(self, chapter_id: str) -> float | None:
        """Return the pending deadline for *chapter_id*, if any."""
        with self._guard:
            pending = self._pending.get(chapter_id)
            return None if pending is None else pending.deadline

    def shutdown(self) -> None:
        """Cancel every scheduled deadline."""
        with self._guard:
            pending = list(self._pending.values())
            self._pending.clear()
        for entry in pending:
            entry.timer.cancel()

    def _fire(self, chapter_id: str, token: int) -> None:
        with self._guard:
            pending = self._pending.get(chapter_id)
            if pending is None or pending.token != token:
                return
            del self._pending[chapter_id]
            make_job = pending.make_job
        try:
            make_job()
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Structured attribution failed for chapter %s", chapter_id)
