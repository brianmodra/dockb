"""Sliding-window limits on how often one key may make a request."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Sequence
from datetime import datetime

Clock = Callable[[], datetime]


class RequestLimit:  # pylint: disable=too-few-public-methods
    """Allow each key at most a number of requests in each of several windows.

    *rules* pairs a request count with a window in seconds, for example ``(1, 60)`` and
    ``(5, 3600)`` for one a minute and five an hour. A refused request is not counted,
    so waiting out the answer is always enough to be let through. Counts live in memory
    and reset on restart, like ``LoginThrottle``.
    """

    def __init__(self, clock: Clock, rules: Sequence[tuple[int, float]]) -> None:
        self._clock = clock
        self._rules = tuple(rules)
        self._longest = max(window for _, window in self._rules)
        self._hits: dict[str, deque[datetime]] = {}
        self._lock = threading.Lock()

    def take(self, key: str) -> float:
        """Count one request for *key* and return 0, or return the seconds left to wait."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and (now - hits[0]).total_seconds() >= self._longest:
                hits.popleft()
            wait = max((self._wait(hits, now, limit, window) for limit, window in self._rules), default=0.0)
            if wait > 0:
                return wait
            hits.append(now)
            return 0.0

    @staticmethod
    def _wait(hits: deque[datetime], now: datetime, limit: int, window: float) -> float:
        """Seconds until a request fits within *limit* per *window*, or 0 when it fits now."""
        recent = [hit for hit in hits if (now - hit).total_seconds() < window]
        if len(recent) < limit:
            return 0.0
        oldest_that_must_expire = recent[len(recent) - limit]
        return window - (now - oldest_that_must_expire).total_seconds()
