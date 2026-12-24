"""The dirty list of chapters waiting for the model, and the one worker that runs them."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from dockb.infrastructure.accounts.pending_work import PendingWork
from dockb.services.after_hours import AfterHours, next_after_hours_start, server_after_hours

logger = logging.getLogger(__name__)

AttributionJob = Callable[[], object]

MAX_SLEEP_SECONDS = 3600.0


class PendingWorkStore(Protocol):
    """Where the waiting work is kept between restarts."""

    def put_pending_work(self, work: PendingWork) -> None:
        """Store *work*, replacing any row with the same key."""

    def delete_pending_work(self, key: str) -> None:
        """Remove the row for *key*."""


def start_thread(target: Callable[[], None]) -> None:
    """Run the worker *target* on a daemon thread."""
    threading.Thread(target=target, name="attribution-worker", daemon=True).start()


def utc_now() -> datetime:
    """The current time as an aware UTC datetime."""
    return datetime.now(timezone.utc)


@dataclass
class _DirtyChapter:
    """One entry of the list; an entry with no owner is work to run at once."""

    run_job: AttributionJob
    owner: str | None
    saved_at: datetime


class AfterHoursScheduler:
    """Run each saved chapter's model work after hours, once per key however often the chapter is saved.

    A saved chapter's entry is due once the clock passes the first after-hours
    start following its last save, by its account's own setting. A job given
    to :meth:`run_now` is due at once. One worker runs the due entries one at a
    time, and only while *may_run* allows it. Whatever makes *may_run* turn true
    must call :meth:`wake`, and so must a change to an account's after hours.
    """

    def __init__(
        self,
        *,
        clock: Callable[[], datetime] = utc_now,
        after_hours_for: Callable[[str], AfterHours] = lambda _owner: server_after_hours(),
        may_run: Callable[[], bool] = lambda: True,
        store: PendingWorkStore | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._after_hours_for = after_hours_for
        self._may_run = may_run
        self._dirty: dict[str, _DirtyChapter] = {}
        self._changed = threading.Condition()
        self._woken = False
        self._worker_started = False
        self._stopped = False

    def schedule(  # pylint: disable=too-many-arguments
        self, key: str, run_job: AttributionJob, *, owner: str, kind: str, document_id: str | None = None
    ) -> None:
        """Put *key* on the dirty list as saved now by *owner*, replacing its entry and its stored row.

        *kind* and *document_id* are what the stored row needs to rebuild *run_job* after a restart.
        """
        saved_at = self._clock()
        work = PendingWork(key=key, kind=kind, owner=owner, saved_at=saved_at, document_id=document_id)
        self._put(key, _DirtyChapter(run_job=run_job, owner=owner, saved_at=saved_at), work_to_store=work)

    def restore(self, work: PendingWork, run_job: AttributionJob) -> None:
        """Put stored *work* back on the list as it was saved, without writing it again."""
        self._put(work.key, _DirtyChapter(run_job=run_job, owner=work.owner, saved_at=work.saved_at))

    def run_now(self, key: str, run_job: AttributionJob) -> None:
        """Put *key* on the list due at once, replacing its entry."""
        self._put(key, _DirtyChapter(run_job=run_job, owner=None, saved_at=self._clock()))

    def discard(self, key: str) -> None:
        """Take *key* off the dirty list and out of the store without running its job."""
        with self._changed:
            self._dirty.pop(key, None)
            self._forget_work(key)

    def wake(self) -> None:
        """Make the worker look at the list again."""
        with self._changed:
            self._woken = True
            self._changed.notify_all()

    def run_due_chapters(self) -> bool:
        """Make one pass over the list, running each due entry; say whether any ran."""
        with self._changed:
            keys = list(self._dirty)
        any_ran = False
        for key in keys:
            if not self._may_run():
                break
            chapter = self._take_if_due(key)
            if chapter is not None:
                self._run(key, chapter.run_job)
                if chapter.owner is not None:
                    self._forget_finished_work(key)
                any_ran = True
        return any_ran

    def seconds_to_sleep(self) -> float:
        """How long the worker may sleep when nothing wakes it, at most ``MAX_SLEEP_SECONDS``."""
        if not self._may_run():
            return MAX_SLEEP_SECONDS
        with self._changed:
            chapters = list(self._dirty.values())
        return min([MAX_SLEEP_SECONDS, *(self._seconds_until_due(chapter) for chapter in chapters)])

    def shutdown(self) -> None:
        """Drop every entry and stop the worker, without waiting for a job that is running."""
        with self._changed:
            self._stopped = True
            self._dirty.clear()
        self.wake()

    def _put(self, key: str, chapter: _DirtyChapter, *, work_to_store: PendingWork | None = None) -> None:
        """Put *chapter* on the list under *key*, and store *work_to_store* with it.

        The list and the store change under one lock, so a save that lands while
        a job for the same key ends cannot have its row removed with that job's.
        """
        with self._changed:
            if self._stopped:
                return
            self._dirty[key] = chapter
            if work_to_store is not None:
                self._store_work(work_to_store)
            start_worker = not self._worker_started
            self._worker_started = True
        if start_worker:
            start_thread(self._worker_loop)
        self.wake()

    def _store_work(self, work: PendingWork) -> None:
        if self._store is None:
            return
        try:
            self._store.put_pending_work(work)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Could not store the model work waiting for %s; it waits in memory only", work.key)

    def _forget_work(self, key: str) -> None:
        if self._store is None:
            return
        try:
            self._store.delete_pending_work(key)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Could not remove the stored model work for %s", key)

    def _seconds_until_due(self, chapter: _DirtyChapter) -> float:
        if chapter.owner is None:
            return 0.0
        due_at = next_after_hours_start(chapter.saved_at, self._after_hours_for(chapter.owner))
        return max(0.0, (due_at - self._clock()).total_seconds())

    def _take_if_due(self, key: str) -> _DirtyChapter | None:
        with self._changed:
            chapter = self._dirty.get(key)
            if chapter is None or self._seconds_until_due(chapter) > 0:
                return None
            return self._dirty.pop(key)

    def _forget_finished_work(self, key: str) -> None:
        """Remove the row of a job that has ended, unless the row belongs to a save made while it ran.

        After a shutdown the list no longer shows such a save, so the row stays; running a finished job again
        costs little, because it skips what is already judged.
        """
        with self._changed:
            newer = self._dirty.get(key)
            if not self._stopped and (newer is None or newer.owner is None):
                self._forget_work(key)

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
    def _run(key: str, run_job: AttributionJob) -> None:
        try:
            run_job()
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Model work failed for %s", key)
