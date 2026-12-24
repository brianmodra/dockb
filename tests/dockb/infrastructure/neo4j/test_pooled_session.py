"""Tests for PooledSession."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from neo4j import Query
from neo4j.exceptions import TransientError

from dockb.infrastructure.neo4j.pooled_session import RESULTS_DECODED_AT_ONCE, PooledSession
from dockb.infrastructure.neo4j.session_factory import Neo4jLimits
from dockb.services.document_locks import DocumentLocks


class _Transaction:
    def __init__(self, session: _Session) -> None:
        self._session = session

    def __enter__(self) -> _Transaction:
        self._session.events.append("begin")
        return self

    def __exit__(self, exc_type: object, *_exc: object) -> None:
        self._session.events.append("commit" if exc_type is None else "rollback")

    def run(self, query: str, _parameters: Any = None) -> None:
        self._session.events.append(query)


class _Result:
    """A driver result: `peek` waits for the query's first row, and iterating decodes the rows."""

    def __init__(self, session: _Session, query: str) -> None:
        self._session = session
        self._query = query

    def peek(self) -> str:
        self._session.on_run(self._query)
        return "a"

    def __iter__(self) -> Iterator[str]:
        self._session.on_decode()
        for row in ("a", "b"):
            assert "closed" not in self._session.events
            yield row


class _Session:
    """A driver session whose rows can only be read while it is open."""

    def __init__(self, on_run: Callable[[str], None], on_decode: Callable[[], None]) -> None:
        self.on_run = on_run
        self.on_decode = on_decode
        self.events: list[str] = []
        self.timeouts: list[float | None] = []
        self.arguments: list[tuple[Any, dict[str, Any]]] = []

    def run(self, query: Query, parameters: Any = None, **kwargs: Any) -> _Result:
        self.arguments.append((parameters, kwargs))
        self.timeouts.append(query.timeout)
        return _Result(self, query.text)

    def begin_transaction(self, **kwargs: Any) -> _Transaction:
        self.arguments.append((None, kwargs))
        return _Transaction(self)


class _SessionFactory:  # pylint: disable=too-few-public-methods
    def __init__(self, on_run: Callable[[str], None] = lambda _query: None, on_decode: Callable[[], None] = lambda: None) -> None:
        self._on_run = on_run
        self._on_decode = on_decode
        self.limits = Neo4jLimits(transaction_seconds=42)
        self.sessions: list[_Session] = []

    @contextmanager
    def session(self) -> Generator[_Session, None, None]:
        session = _Session(self._on_run, self._on_decode)
        self.sessions.append(session)
        try:
            yield session
        finally:
            session.events.append("closed")


def _run_together(*actions: Callable[[], None]) -> list[BaseException]:
    """Run each action on its own thread and return whatever they raised."""
    errors: list[BaseException] = []

    def guarded(action: Callable[[], None]) -> None:
        try:
            action()
        except BaseException as exc:  # pylint: disable=broad-exception-caught
            errors.append(exc)

    threads = [threading.Thread(target=guarded, args=(action,)) for action in actions]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    return errors


class TestRun:
    def test_returns_every_row_and_closes_the_session(self) -> None:
        factory = _SessionFactory()
        assert PooledSession(factory, DocumentLocks()).run("q", {"id": "d1"}, extra=3) == ["a", "b"]  # type: ignore[arg-type]
        assert factory.sessions[0].events == ["closed"]
        assert factory.sessions[0].arguments == [({"id": "d1"}, {"extra": 3})]

    def test_limits_how_long_the_query_may_take(self) -> None:
        factory = _SessionFactory()
        PooledSession(factory, DocumentLocks()).run("q")  # type: ignore[arg-type]
        assert factory.sessions[0].timeouts == [42]

    def test_runs_the_query_again_after_a_deadlock(self) -> None:
        outcomes: Iterator[Exception | None] = iter([TransientError("deadlock"), None])

        def deadlock_once(_query: str) -> None:
            if (error := next(outcomes)) is not None:
                raise error

        factory = _SessionFactory(deadlock_once)
        assert PooledSession(factory, DocumentLocks()).run("q") == ["a", "b"]  # type: ignore[arg-type]
        assert [session.events for session in factory.sessions] == [["closed"], ["closed"]]

    def test_opens_a_session_for_each_query(self) -> None:
        factory = _SessionFactory()
        session = PooledSession(factory, DocumentLocks())  # type: ignore[arg-type]
        session.run("one")
        session.run("two")
        assert len(factory.sessions) == 2

    def test_slow_queries_leave_the_others_free_to_run(self) -> None:
        many = 10
        all_running = threading.Barrier(many, timeout=5)
        factory = _SessionFactory(lambda _query: all_running.wait() and None)
        session = PooledSession(factory, DocumentLocks())  # type: ignore[arg-type]
        assert not _run_together(*[lambda: session.run("slow") and None] * many)

    def test_only_a_few_results_are_decoded_at_once(self) -> None:
        guard = threading.Lock()
        decoding, most = 0, 0

        def decode() -> None:
            nonlocal decoding, most
            with guard:
                decoding += 1
                most = max(most, decoding)
            time.sleep(0.01)
            with guard:
                decoding -= 1

        session = PooledSession(_SessionFactory(on_decode=decode), DocumentLocks())  # type: ignore[arg-type]
        assert not _run_together(*[lambda: session.run("load") and None] * 12)
        assert most == RESULTS_DECODED_AT_ONCE

    def test_two_queries_of_one_account_run_at_the_same_time(self) -> None:
        both_running = threading.Barrier(2, timeout=5)
        factory = _SessionFactory(lambda _query: both_running.wait() and None)
        session = PooledSession(factory, DocumentLocks())  # type: ignore[arg-type]

        def load() -> None:
            session.run("load", {"owner": "acct-1"})

        assert not _run_together(load, load)

    def test_closes_the_session_when_the_query_raises(self) -> None:
        def fail(_query: str) -> None:
            raise RuntimeError("boom")

        factory = _SessionFactory(fail)
        with pytest.raises(RuntimeError, match="boom"):
            PooledSession(factory, DocumentLocks()).run("q")  # type: ignore[arg-type]
        assert factory.sessions[0].events == ["closed"]


class TestBeginTransaction:
    def test_commits_and_then_closes_the_session(self) -> None:
        factory = _SessionFactory()
        session = PooledSession(factory, DocumentLocks())  # type: ignore[arg-type]
        with session.begin_transaction(metadata={"owner": "acct-1"}) as tx:
            tx.run("one")
            tx.run("two")
        assert len(factory.sessions) == 1
        assert factory.sessions[0].events == ["begin", "one", "two", "commit", "closed"]
        assert factory.sessions[0].arguments == [(None, {"metadata": {"owner": "acct-1"}, "timeout": 42})]

    def test_a_failed_transaction_rolls_back_and_closes_the_session(self) -> None:
        factory = _SessionFactory()
        with pytest.raises(RuntimeError, match="boom"):
            with PooledSession(factory, DocumentLocks()).begin_transaction(metadata={"owner": "acct-1"}):  # type: ignore[arg-type]
                raise RuntimeError("boom")
        assert factory.sessions[0].events == ["begin", "rollback", "closed"]

    def test_refuses_a_transaction_that_names_no_owner(self) -> None:
        factory = _SessionFactory()
        with pytest.raises(ValueError, match="owner"):
            with PooledSession(factory, DocumentLocks()).begin_transaction():  # type: ignore[arg-type]
                pass
        assert not factory.sessions


class TestAccounts:
    """Neo4j lets a query see part of a transaction that commits while it runs."""

    def test_one_accounts_save_makes_no_other_account_wait(self) -> None:
        session = PooledSession(_SessionFactory(), DocumentLocks())  # type: ignore[arg-type]
        both_open = threading.Barrier(2, timeout=5)

        def save_as(owner: str) -> None:
            with session.begin_transaction(metadata={"owner": owner}):
                session.run("load", {"owner": "acct-3"})
                both_open.wait()

        assert not _run_together(lambda: save_as("acct-1"), lambda: save_as("acct-2"))

    def test_a_read_waits_until_the_same_accounts_save_is_committed(self) -> None:
        factory = _SessionFactory()
        session = PooledSession(factory, DocumentLocks())  # type: ignore[arg-type]
        reader = threading.Thread(target=session.run, args=("load", {"owner": "acct-1"}))
        with session.begin_transaction(metadata={"owner": "acct-1"}):
            reader.start()
            reader.join(0.1)
            assert reader.is_alive()
            assert len(factory.sessions) == 1
        reader.join(5)
        assert not reader.is_alive()
        assert len(factory.sessions) == 2

    def test_a_save_waits_until_the_same_accounts_reads_have_their_rows(self) -> None:
        reading, finish = threading.Event(), threading.Event()

        def slow(_query: str) -> None:
            reading.set()
            assert finish.wait(5)

        factory = _SessionFactory(slow)
        session = PooledSession(factory, DocumentLocks())  # type: ignore[arg-type]
        committed = threading.Event()

        def save() -> None:
            with session.begin_transaction(metadata={"owner": "acct-1"}):
                committed.set()

        reader = threading.Thread(target=session.run, args=("load", {"owner": "acct-1"}))
        writer = threading.Thread(target=save)
        reader.start()
        assert reading.wait(5)
        writer.start()
        assert not committed.wait(0.1)
        finish.set()
        assert committed.wait(5)
        reader.join(5)
        writer.join(5)

    def test_a_failed_save_lets_the_account_read_again(self) -> None:
        session = PooledSession(_SessionFactory(), DocumentLocks())  # type: ignore[arg-type]
        with pytest.raises(RuntimeError, match="boom"):
            with session.begin_transaction(metadata={"owner": "acct-1"}):
                raise RuntimeError("boom")
        assert not _run_together(lambda: session.run("load", {"owner": "acct-1"}) and None)
