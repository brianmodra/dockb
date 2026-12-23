"""The session interface that repositories and the unit of work run through."""

from typing import Any, Protocol


class SessionLike(Protocol):
    """What every repository's session does: run one query, or open one transaction.

    A bare neo4j session satisfies it, which is what a single-threaded command-line
    tool uses. The server uses a
    :class:`~dockb.infrastructure.neo4j.pooled_session.PooledSession`.
    """

    def run(self, query: str, parameters: Any = None, **kwargs: Any) -> Any:
        """One query; a bare session answers the driver's own streaming result."""

    def begin_transaction(self, *args: Any, **kwargs: Any) -> Any:
        """One managed transaction, entered with a with-block."""
