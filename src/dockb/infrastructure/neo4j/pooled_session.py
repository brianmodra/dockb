"""A session that many threads can use at once, each query on its own pooled connection."""

import threading
from collections.abc import Generator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from typing import Any, Protocol

from neo4j import Query, Transaction

from dockb.infrastructure.neo4j.retry import retry_transient_errors
from dockb.infrastructure.neo4j.session_factory import SessionFactory

# Decoding rows is Python work, which runs on one thread at a time. Many threads decoding
# at once finish later than a few taking turns, because the driver gives up its turn
# at every small read from the connection.
RESULTS_DECODED_AT_ONCE = 2


class AccountLocks(Protocol):
    """A read/write lock for each account id."""

    def shared(self, key: str, /) -> AbstractContextManager[None]:
        """Hold the account's lock together with its other readers."""

    def exclusive(self, key: str, /) -> AbstractContextManager[None]:
        """Hold the account's lock alone."""


class PooledSession:
    """Opens a driver session for each query and for each transaction.

    Neo4j isolates transactions only as far as "read committed": a query that is still
    matching while another transaction commits returns part of the old graph and part
    of the new one. A manuscript belongs to one account, so an account's queries and its
    transactions take turns, while different accounts never wait for each other.
    """

    def __init__(self, session_factory: SessionFactory, account_locks: AccountLocks) -> None:
        self._session_factory = session_factory
        self._account_locks = account_locks
        self._decoding = threading.BoundedSemaphore(RESULTS_DECODED_AT_ONCE)

    def run(self, query: str, parameters: Any = None, **kwargs: Any) -> list[Any]:
        """Run one query and return all its rows, which are unreadable once its session closes.

        The ``owner`` parameter names the account whose transactions the query must not
        overlap.
        """
        owner = (parameters or {}).get("owner")
        limited_query = Query(query, timeout=self._session_factory.limits.transaction_seconds)

        def read_all_rows() -> list[Any]:
            turn = self._account_locks.shared(owner) if owner is not None else nullcontext()
            with turn, self._session_factory.session() as session:
                result = session.run(limited_query, parameters, **kwargs)
                # Waiting for the first row happens outside the semaphore, so that slow queries do not hold it.
                result.peek()
                with self._decoding:
                    return list(result)

        return retry_transient_errors(read_all_rows)

    @contextmanager
    def begin_transaction(self, *, metadata: dict[str, Any] | None = None) -> Generator[Transaction, None, None]:
        """Open one transaction, which commits on a clean exit and otherwise rolls back.

        ``metadata["owner"]`` names the account whose manuscript it changes. Every query
        inside the block goes through the transaction: :meth:`run` uses another
        connection, and for the same account it would wait for this block forever.
        """
        owner = (metadata or {}).get("owner")
        if owner is None:
            raise ValueError("a transaction must name its owner in metadata")
        with (
            self._account_locks.exclusive(owner),
            self._session_factory.session() as session,
            session.begin_transaction(metadata=metadata, timeout=self._session_factory.limits.transaction_seconds) as transaction,
        ):
            yield transaction
