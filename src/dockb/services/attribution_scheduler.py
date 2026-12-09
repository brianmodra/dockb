"""The dirty list of chapters waiting for the model, and the one worker that runs them."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

logger = logging.getLogger(__name__)

AttributionJob = Callable[[], object]


def start_thread(target: Callable[[], None]) -> None:
    """Run the worker *target* on a daemon thread."""
    threading.Thread(target=target, name="attribution-worker", daemon=True).start()


@dataclass
class _DirtyChapter:
    saved_at: float
    run_job: AttributionJob
    ready_to_process: bool = False


class DelayedAttributionScheduler:
    """Run each saved chapter's model work once the writer has finished with it.

    A chapter on the dirty list is due when it is ready to process, or *delay*
    seconds after its last save. One worker runs the due chapters one at a
    time, and only while *may_run* allows it. Whatever makes *may_run* turn
    true must call :meth:`wake`. Nothing is written to disk; a restart clears
    the list.
    """

    def __init__(
        self,
        *,
        delay: float = 300.0,
        clock: Callable[[], float] = monotonic,
        may_run: Callable[[], bool] = lambda: True,
    ) -> None:
        self._delay = delay
        self._clock = clock
        self._may_run = may_run
        self._dirty: dict[str, _DirtyChapter] = {}
        self._changed = threading.Condition()
        self._woken = False
        self._worker_started = False
        self._stopped = False

    def schedule(self, chapter_id: str, run_job: AttributionJob) -> None:
        """Put *chapter_id* on the dirty list as saved now, replacing its entry."""
        with self._changed:
            if self._stopped:
                return
            self._dirty[chapter_id] = _DirtyChapter(saved_at=self._clock(), run_job=run_job)
            start_worker = not self._worker_started
            self._worker_started = True
        if start_worker:
            start_thread(self._worker_loop)
        self.wake()

    def mark_ready(self, chapter_id: str) -> None:
        """Make *chapter_id* due now; a chapter that is not on the list is ignored."""
        with self._changed:
            chapter = self._dirty.get(chapter_id)
            if chapter is None:
                return
            chapter.ready_to_process = True
        self.wake()

    def discard(self, chapter_id: str) -> None:
        """Take *chapter_id* off the dirty list without running its job."""
        with self._changed:
            self._dirty.pop(chapter_id, None)

    def wake(self) -> None:
        """Make the worker look at the list again."""
        with self._changed:
            self._woken = True
            self._changed.notify_all()

    def run_due_chapters(self) -> bool:
        """Make one pass over the list, running each due chapter; say whether any ran."""
        with self._changed:
            chapter_ids = list(self._dirty)
        any_ran = False
        for chapter_id in chapter_ids:
            if not self._may_run():
                break
            chapter = self._take_if_due(chapter_id)
            if chapter is not None:
                self._run(chapter_id, chapter.run_job)
                any_ran = True
        return any_ran

    def seconds_to_sleep(self) -> float:
        """How long the worker may sleep when nothing wakes it."""
        if not self._may_run():
            return self._delay
        with self._changed:
            return min((self._seconds_until_due(chapter) for chapter in self._dirty.values()), default=self._delay)

    def shutdown(self) -> None:
        """Drop every entry and stop the worker, without waiting for a job that is running."""
        with self._changed:
            self._stopped = True
            self._dirty.clear()
        self.wake()

    def _seconds_until_due(self, chapter: _DirtyChapter) -> float:
        if chapter.ready_to_process:
            return 0.0
        return max(0.0, chapter.saved_at + self._delay - self._clock())

    def _take_if_due(self, chapter_id: str) -> _DirtyChapter | None:
        with self._changed:
            chapter = self._dirty.get(chapter_id)
            if chapter is None or self._seconds_until_due(chapter) > 0:
                return None
            return self._dirty.pop(chapter_id)

    def _worker_loop(self) -> None:
        while True:
            with self._changed:
                if self._stopped:
                    return
                # Cleared before the pass, so a wake that arrives during it is not slept through.
                self._woken = False
            if self.run_due_chapters():
                continue
            timeout = self.seconds_to_sleep()
            with self._changed:
                self._changed.wait_for(lambda: self._woken, timeout)

    @staticmethod
    def _run(chapter_id: str, run_job: AttributionJob) -> None:
        try:
            run_job()
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Structured attribution failed for chapter %s", chapter_id)
