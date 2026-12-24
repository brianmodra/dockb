"""The connection, time and retry limits against a real Neo4j."""

import os
import threading
import time
import uuid
from collections.abc import Generator

import pytest
from neo4j.exceptions import ConnectionAcquisitionTimeoutError, Neo4jError, TransientError

from dockb.infrastructure.neo4j.pooled_session import PooledSession
from dockb.infrastructure.neo4j.retry import retry_transient_errors
from dockb.infrastructure.neo4j.session_factory import Neo4jLimits, SessionFactory
from dockb.services.document_locks import DocumentLocks

pytestmark = pytest.mark.integration


@pytest.fixture()
def session() -> Generator[PooledSession, None, None]:
    factory = SessionFactory(
        os.environ.get("NEO4J_URL", "bolt://localhost:7687"),
        user=os.environ.get("NEO4J_USER", "neo4j"),
        password=os.environ.get("NEO4J_PASSWORD", ""),
        limits=Neo4jLimits(max_connections=2, connection_wait_seconds=0.5, transaction_seconds=1),
    )
    yield PooledSession(factory, DocumentLocks())
    factory.close()


def test_a_query_fails_quickly_when_every_connection_is_taken(session: PooledSession) -> None:
    with session.begin_transaction(metadata={"owner": "one"}) as one, session.begin_transaction(metadata={"owner": "two"}) as two:
        one.run("RETURN 1").consume()
        two.run("RETURN 1").consume()
        started = time.monotonic()
        with pytest.raises(ConnectionAcquisitionTimeoutError):
            session.run("RETURN 1")
        assert time.monotonic() - started < 3
    assert session.run("RETURN 1 AS one")[0]["one"] == 1


def test_a_runaway_query_is_stopped(session: PooledSession) -> None:
    started = time.monotonic()
    with pytest.raises(Neo4jError) as raised:
        session.run("UNWIND range(1, 100000000000) AS n WITH n WHERE n % 7 = 8 RETURN count(n)")
    assert "TransactionTimedOut" in str(raised.value.code)
    assert time.monotonic() - started < 15


def test_two_deadlocked_transactions_both_finish(session: PooledSession) -> None:
    run_id = str(uuid.uuid4())
    session.run("UNWIND ['a', 'b'] AS name CREATE (:DeadlockTest {run: $run, name: name, visits: 0})", {"run": run_id})
    visit = "MATCH (n:DeadlockTest {run: $run, name: $name}) SET n.visits = n.visits + 1"
    both_hold_one = threading.Barrier(2)
    deadlocks: list[TransientError] = []
    errors: list[BaseException] = []

    def visit_in_order(owner: str, names: str) -> None:
        first_attempt = True

        def work() -> None:
            nonlocal first_attempt
            try:
                with session.begin_transaction(metadata={"owner": owner}) as tx:
                    tx.run(visit, {"run": run_id, "name": names[0]}).consume()
                    if first_attempt:
                        first_attempt = False
                        both_hold_one.wait(5)
                    tx.run(visit, {"run": run_id, "name": names[1]}).consume()
            except TransientError as exc:
                deadlocks.append(exc)
                raise

        try:
            retry_transient_errors(work)
        except BaseException as exc:  # pylint: disable=broad-exception-caught
            errors.append(exc)

    threads = [threading.Thread(target=visit_in_order, args=arguments) for arguments in (("one", "ab"), ("two", "ba"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    rows = session.run("MATCH (n:DeadlockTest {run: $run}) WITH n, n.visits AS visits DETACH DELETE n RETURN visits", {"run": run_id})
    assert not errors
    assert deadlocks
    assert [row["visits"] for row in rows] == [2, 2]
