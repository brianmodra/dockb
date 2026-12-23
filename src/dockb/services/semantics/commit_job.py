"""CommitJob — saves previously-modified models in a UnitOfWork of its own."""

from typing import Any

from dockb.infrastructure.neo4j.unit_of_work_factory import UnitOfWorkFactory
from dockb.models.base import DockbModel
from dockb.services.semantics.job import Job


class CommitJob(Job):
    """Job that saves previously-modified models together, in one transaction.

    A model edited again since the job was queued is reconstructed here, because no
    other job holds this job's UnitOfWork and could save it later.
    """

    def __init__(self, factory: UnitOfWorkFactory) -> None:
        super().__init__()
        self._factory = factory
        self._models: list[tuple[DockbModel, dict[str, Any]]] = []

    def add(self, model: DockbModel, **parent_ids: str) -> None:
        """Register a model and its parent IDs for later dispatch."""
        self._models.append((model, parent_ids))

    def run(self) -> None:
        """Register every model, then save them, reconstructing any that are dirty."""
        uow = self._factory.get_unit_of_work()
        for model, parent_ids in self._models:
            uow.register(model, **parent_ids)
        if any(model.dirty for model, _ in self._models):
            uow.flush_pending()
        else:
            uow.commit()
