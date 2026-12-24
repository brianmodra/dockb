"""Factory and lifecycle manager for Neo4j sessions."""

from __future__ import annotations

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from math import ceil

from neo4j import GraphDatabase, NotificationDisabledClassification, Session

# A young database has none of the MENTIONS graph yet, so every query that
# optionally reads it reports "the relationship type / property does not
# exist". That is an UNRECOGNIZED notification, not a fault: the queries all
# coalesce the absent values, so the class is silenced and the other
# severities keep announcing themselves.
_DISABLED_NOTIFICATIONS = [NotificationDisabledClassification.UNRECOGNIZED]


@dataclass(frozen=True)
class Neo4jLimits:
    """How much of the database one server process may use, and for how long."""

    max_connections: int = 100
    connection_wait_seconds: float = 5.0
    transaction_seconds: float = 60.0

    @classmethod
    def from_env(cls, environment: Mapping[str, str]) -> Neo4jLimits:
        """Read the limits from *environment*, keeping the default of any that is absent or empty."""
        return cls(
            max_connections=ceil(_positive_number(environment, "NEO4J_MAX_CONNECTIONS", cls.max_connections)),
            connection_wait_seconds=_positive_number(environment, "NEO4J_CONNECTION_WAIT_SECONDS", cls.connection_wait_seconds),
            transaction_seconds=_positive_number(environment, "NEO4J_TRANSACTION_SECONDS", cls.transaction_seconds),
        )


def _positive_number(environment: Mapping[str, str], name: str, default: float) -> float:
    """The number *name* holds, or *default* when it is absent or empty."""
    text = environment.get(name, "").strip()
    if not text:
        return default
    try:
        number = float(text)
    except ValueError:
        number = 0
    if not 0 < number < float("inf"):
        raise ValueError(f"{name} must be a positive number, not {text!r}")
    return number


class SessionFactory:
    """Wraps a ``neo4j.Driver`` and provides contextual session creation."""

    def __init__(self, uri: str, user: str, password: str, limits: Neo4jLimits | None = None) -> None:
        self.limits = limits or Neo4jLimits()
        self._driver = GraphDatabase.driver(
            uri,
            auth=(user, password),
            notifications_disabled_classifications=_DISABLED_NOTIFICATIONS,
            max_connection_pool_size=self.limits.max_connections,
            connection_acquisition_timeout=self.limits.connection_wait_seconds,
        )
        self._closed = False

    @contextmanager
    def session(self) -> Generator[Session, None, None]:
        """Yield a :class:`neo4j.Session` obtained from the internal driver."""
        with self._driver.session() as session:
            yield session

    def close(self) -> None:
        """Release the underlying driver and its connection pool."""
        if self._closed:
            return
        self._closed = True
        self._driver.close()
