"""Tests for RequestLimit — sliding-window request counts per key."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from dockb.infrastructure.session.request_limit import RequestLimit


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def test_requests_within_the_limit_are_let_through() -> None:
    limit = RequestLimit(_Clock(), [(2, 60)])
    assert limit.take("a") == 0
    assert limit.take("a") == 0


def test_a_request_over_the_limit_says_how_long_to_wait() -> None:
    clock = _Clock()
    limit = RequestLimit(clock, [(2, 60)])
    limit.take("a")
    clock.advance(10)
    limit.take("a")

    assert limit.take("a") == 50


def test_waiting_the_answer_out_lets_the_request_through() -> None:
    clock = _Clock()
    limit = RequestLimit(clock, [(1, 60)])
    limit.take("a")
    clock.advance(limit.take("a"))

    assert limit.take("a") == 0


def test_every_rule_must_allow_the_request() -> None:
    clock = _Clock()
    limit = RequestLimit(clock, [(1, 60), (2, 3600)])
    limit.take("a")
    clock.advance(61)
    limit.take("a")
    clock.advance(61)

    assert limit.take("a") == 3600 - 122


def test_keys_are_counted_apart() -> None:
    limit = RequestLimit(_Clock(), [(1, 60)])
    limit.take("a")
    assert limit.take("b") == 0


def test_a_refused_request_is_not_counted() -> None:
    clock = _Clock()
    limit = RequestLimit(clock, [(1, 60)])
    limit.take("a")
    for _ in range(5):
        limit.take("a")
    clock.advance(60)

    assert limit.take("a") == 0
