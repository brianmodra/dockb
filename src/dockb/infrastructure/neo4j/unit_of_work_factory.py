"""Factory that gives each save its own UnitOfWork."""

from typing import Any

from dockb.infrastructure.neo4j.serialized_session import SessionLike
from dockb.infrastructure.neo4j.session_factory import SessionFactory
from dockb.infrastructure.neo4j.unit_of_work import UnitOfWork, session_from_repos
from dockb.models.base import DockbModel


class UnitOfWorkFactory:  # pylint: disable=too-few-public-methods
    """Builds a UnitOfWork for each save.

    Saves run on many threads at once, so a UnitOfWork is never shared: one that two
    saves registered with would write, or clear, the other's models.
    """

    def __init__(
        self,
        repos: dict[type[DockbModel], Any],
        session_factory: SessionFactory,
        reconstructor: Any,
        session: SessionLike | None = None,
    ) -> None:
        self._repos = repos
        self._session_factory = session_factory
        self._reconstructor = reconstructor
        self._session = session if session is not None else session_from_repos(repos)

    def get_unit_of_work(self) -> UnitOfWork:
        """Return a new UnitOfWork, which belongs to the caller alone."""
        return UnitOfWork(repos=self._repos, reconstructor=self._reconstructor, session=self._session)
