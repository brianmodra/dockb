"""Exponential backoff on password sign-in attempts, per username and per IP address."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from datetime import datetime

Clock = Callable[[], datetime]

_DEFAULT_MAX_ATTEMPTS = 5
_DEFAULT_ADDRESS_MAX_ATTEMPTS = 20
_DEFAULT_BASE_DELAY = 1.0
_DEFAULT_MAX_DELAY = 300.0
_DEFAULT_DECAY = 900.0
# Enough to reach the longest delay from either threshold, so more would change nothing.
_REMEMBERED_FAILURES = 64


class LoginThrottle:  # pylint: disable=too-many-instance-attributes
    """Lengthen the wait after failed sign-ins, per username and per IP address.

    Backoff, not lockout. A lockout is a weapon that anyone can point at a known user.
    Backoff slows the same attacker while never closing the door to the person who owns
    the account.

    A delay is charged once a key passes its limit of failures, and doubles with each
    failure after that up to ``max_delay``. A username's failures count until ``decay``
    seconds pass without one, or until a sign-in succeeds.

    An address differs in three ways, because an office of many people can share one. Its
    limit is higher. It counts only the failures of the last ``decay`` seconds, since in a
    busy office there may never be a quiet spell to reset it. A success does not clear it,
    or anyone holding one valid account could keep guessing at the others.

    Counters live in memory and reset on restart: the limit
    is therefore per server process, not per deployment. That is accepted, since the
    process is the thing an attacker is throttled against and restarting it is not
    something they can do.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        clock: Clock,
        *,
        max_attempts: int = _DEFAULT_MAX_ATTEMPTS,
        address_max_attempts: int = _DEFAULT_ADDRESS_MAX_ATTEMPTS,
        base_delay: float = _DEFAULT_BASE_DELAY,
        max_delay: float = _DEFAULT_MAX_DELAY,
        decay: float = _DEFAULT_DECAY,
    ) -> None:
        self._clock = clock
        self._max_attempts = max_attempts
        self._address_max_attempts = address_max_attempts
        self._base_delay = base_delay
        self._max_delay = max_delay
        self._decay = decay
        self._username_failures: dict[str, deque[datetime]] = {}
        self._address_failures: dict[str, deque[datetime]] = {}
        self._last_pruned = clock()
        self._lock = threading.Lock()

    def delay_for(self, username: str, client_ip: str) -> float:
        """Return the seconds *username* or *client_ip* must still wait before another attempt.

        The wait is measured from when the key's last failure arrived, so serving it lets
        the next attempt through rather than being refused for the same count. That keeps
        the delay honest: ``RateLimitedError`` reports how long is genuinely left, and
        waiting that long works. Only a failure that gets through raises the count, so
        simply hammering the endpoint during a wait does not push it further out.

        Reading is free of side effects, so a stale run of failures is treated as zero
        here and cleared by the next ``record_failure``.
        """
        with self._lock:
            return max(
                self._owed(self._username_failures.get(username), self._username_count(username), self._max_attempts),
                self._owed(self._address_failures.get(client_ip), self._address_count(client_ip), self._address_max_attempts),
            )

    def record_failure(self, username: str, client_ip: str) -> None:
        """Count one failed attempt against both *username* and *client_ip*."""
        now = self._clock()
        with self._lock:
            self._prune(now)
            if self._username_count(username) == 0:
                self._username_failures.pop(username, None)
            for failures, key in ((self._username_failures, username), (self._address_failures, client_ip)):
                failures.setdefault(key, deque(maxlen=_REMEMBERED_FAILURES)).append(now)

    def record_success(self, username: str) -> None:
        """Clear *username*'s counter, so a user who fumbles and then signs in is not left waiting."""
        with self._lock:
            self._username_failures.pop(username, None)

    def attempts(self, username: str, client_ip: str) -> int:
        """Return the failures now counted against *username* or *client_ip*, whichever is more."""
        with self._lock:
            return max(self._username_count(username), self._address_count(client_ip))

    @property
    def tracked_keys(self) -> int:
        """How many usernames and addresses have failures held in memory."""
        with self._lock:
            return len(self._username_failures) + len(self._address_failures)

    def _prune(self, now: datetime) -> None:
        """Forget the keys whose failures no longer count, at most once in each ``decay``."""
        if (now - self._last_pruned).total_seconds() < self._decay:
            return
        self._last_pruned = now
        for failures in (self._username_failures, self._address_failures):
            for key in [key for key, times in failures.items() if self._elapsed(times[-1]) >= self._decay]:
                del failures[key]

    def _username_count(self, username: str) -> int:
        """Return *username*'s consecutive failures, or zero if the run has gone stale."""
        times = self._username_failures.get(username)
        if times is None or self._elapsed(times[-1]) >= self._decay:
            return 0
        return len(times)

    def _address_count(self, client_ip: str) -> int:
        """Return the failures from *client_ip* within the last ``decay`` seconds."""
        return sum(self._elapsed(moment) < self._decay for moment in self._address_failures.get(client_ip, ()))

    def _owed(self, times: deque[datetime] | None, count: int, max_attempts: int) -> float:
        """Return the seconds still to be served after *count* failures, the last of *times* being the latest."""
        if times is None or count < max_attempts:
            return 0.0
        # 2.0 rather than 2: an int exponent leaves int ** int typed as Any, which loses
        # the float through the multiplication.
        delay = min(self._base_delay * 2.0 ** (count - max_attempts), self._max_delay)
        return max(0.0, delay - self._elapsed(times[-1]))

    def _elapsed(self, moment: datetime) -> float:
        """Return the seconds since *moment*."""
        return (self._clock() - moment).total_seconds()
