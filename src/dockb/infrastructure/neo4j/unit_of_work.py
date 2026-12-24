"""Unit of Work — tracks models to persist and dispatches them to repositories."""

from functools import partial
from typing import Any

from dockb.infrastructure.neo4j.base import BaseRepository
from dockb.infrastructure.neo4j.retry import retry_transient_errors
from dockb.infrastructure.neo4j.session_like import SessionLike
from dockb.models.base import DataState, DockbModel

# Model type name → required parent_id key for Cypher relationship matching.
# Document is top-level and needs no parent.
_PARENT_REQUIREMENTS: dict[str, str] = {
    "Chapter": "document_id",
    "Paragraph": "chapter_id",
    "Sentence": "paragraph_id",
}

# Model type names, parents before children. Each child's Cypher MATCHes its parent,
# so a child batch written before its parent's batch silently writes nothing.
_HIERARCHY: tuple[str, ...] = ("Document", "Chapter", "Paragraph", "Sentence")


def session_from_repos(repos: dict[type[DockbModel], Any]) -> SessionLike | None:
    """Return the session a set of repositories runs through, if any.

    The unit of work commits through one transaction on this session. Production
    repositories are the concrete subclasses that expose it; a test double has none,
    and its saves then run directly.
    """
    for repo in repos.values():
        if isinstance(repo, BaseRepository):
            return repo.session
    return None


def _hierarchy_rank(type_name: str) -> int:
    """Where *type_name* sits in :data:`_HIERARCHY`; other types rank after it."""
    return _HIERARCHY.index(type_name) if type_name in _HIERARCHY else len(_HIERARCHY)


class UnitOfWork:
    """Collects models whose state needs to be persisted and commits them
    together through the appropriate repositories."""

    def __init__(
        self,
        repos: dict[type[DockbModel], BaseRepository[Any]] | None = None,
        reconstructor: Any | None = None,
        session: SessionLike | None = None,
    ) -> None:
        self._repos = repos
        self._reconstructor = reconstructor
        self._session = session
        self._new: list[tuple[DockbModel, dict[str, str]]] = []
        self._changed: list[tuple[DockbModel, dict[str, str]]] = []
        self._deleted: list[tuple[DockbModel, dict[str, str]]] = []

    def register(self, model: DockbModel, **parent_ids: str) -> None:
        """Track *model* for persistence based on its DataState."""
        required = _PARENT_REQUIREMENTS.get(type(model).__name__)
        if required is not None and required not in parent_ids:
            raise ValueError(f"{type(model).__name__} requires parent_id '{required}'")
        match model.state:
            case DataState.NEW:
                self._new.append((model, parent_ids))
            case DataState.CHANGED:
                self._changed.append((model, parent_ids))
            case DataState.DELETED:
                self._deleted.append((model, parent_ids))

    def commit(
        self,
        repos: dict[type[DockbModel], BaseRepository[Any]] | None = None,
    ) -> None:
        """Strict: validate all entries, then persist. Clears lists only on success."""
        if repos is None:
            repos = self._repos
        if repos is None:
            raise ValueError("No repos available for commit")

        # Pre-validate deleted entries (strict)
        for model, _ in self._deleted:
            if model.state != DataState.DELETED:
                raise ValueError(f"{type(model).__name__} {model.id} is no longer DELETED," f" cannot delete")
            if model.dirty:
                raise ValueError(f"{type(model).__name__} {model.id} is dirty, cannot delete")

        self._persist(repos, lenient=False)

    def _persist(self, repos: dict[type[DockbModel], BaseRepository[Any]], *, lenient: bool) -> None:
        """Write every registered batch inside one transaction, then commit it.

        The transaction *is* the commit: all ``save_many`` calls run through it, so
        the managed context commits on a clean exit or rolls the whole set back when
        any write raises. The tracking lists clear only once the transaction commits.
        """
        if not (self._new or self._changed or self._deleted):
            return
        session = self._session if self._session is not None else session_from_repos(repos)
        if session is None:
            self._write(repos, session=None, lenient=lenient)
        else:
            retry_transient_errors(partial(self._write_in_transaction, repos, session, lenient=lenient))
        self._clear()

    def _write_in_transaction(self, repos: dict[type[DockbModel], BaseRepository[Any]], session: SessionLike, *, lenient: bool) -> None:
        with session.begin_transaction(metadata={"owner": self._owner()}) as tx:
            self._write(repos, session=tx, lenient=lenient)

    def _owner(self) -> str:
        """The account that owns every registered model."""
        entries = self._new + self._changed + self._deleted
        owners = {str(parent_ids.get("owner") or getattr(model, "owner", "")) for model, parent_ids in entries}
        if len(owners) > 1:
            raise ValueError("a unit of work saves the models of one account")
        return owners.pop()

    def _write(
        self,
        repos: dict[type[DockbModel], BaseRepository[Any]],
        *,
        session: SessionLike | None,
        lenient: bool,
    ) -> None:
        """Issue every batch's writes in registration order, through *session*.

        Strict commits batch deletions through ``save_many`` like any other state.
        Lenient flushes write deletions one at a time so a dirty model can still be
        removed (deletion is unconditional)."""
        for entries in (self._new, self._changed):
            for model_type, group in self._group_by_type(entries, parents_first=True):
                self._save_many(repos[model_type], group, session)
        if lenient:
            for model, parent_ids in self._deleted:
                self._save(repos[type(model)], model, parent_ids, session)
        else:
            for model_type, group in self._group_by_type(self._deleted):
                self._save_many(repos[model_type], group, session)

    @staticmethod
    def _save_many(repo: BaseRepository[Any], group: list[tuple[DockbModel, dict[str, str]]], session: SessionLike | None) -> None:
        """Persist *group*; omit the session keyword when there is none to pass."""
        if session is None:
            repo.save_many(group)
        else:
            repo.save_many(group, session=session)

    @staticmethod
    def _save(repo: BaseRepository[Any], model: DockbModel, parent_ids: dict[str, str], session: SessionLike | None) -> None:
        """Persist one *model*; omit the session keyword when there is none to pass."""
        params: dict[str, Any] = dict(parent_ids)
        if session is not None:
            params["session"] = session
        repo.save(model, **params)

    @staticmethod
    def _group_by_type(
        entries: list[tuple[DockbModel, dict[str, str]]],
        *,
        parents_first: bool = False,
    ) -> list[tuple[type[DockbModel], list[tuple[DockbModel, dict[str, str]]]]]:
        """Partition *entries* by model type, so each repository persists its set in one batch.

        Groups keep their first-appearance order unless *parents_first* is set.
        Writes of new and changed models need it: a save registers a changed
        paragraph's NEW sentences before an added NEW paragraph, and the sentence
        batch would otherwise run before the paragraph it MATCHes exists. Types
        outside the hierarchy keep their first-appearance order after it."""
        groups: dict[type[DockbModel], list[tuple[DockbModel, dict[str, str]]]] = {}
        order: list[type[DockbModel]] = []
        for model, parent_ids in entries:
            model_type = type(model)
            if model_type not in groups:
                groups[model_type] = []
                order.append(model_type)
            groups[model_type].append((model, parent_ids))
        if parents_first:
            order.sort(key=lambda model_type: _hierarchy_rank(model_type.__name__))
        return [(model_type, groups[model_type]) for model_type in order]

    def flush_pending(self) -> None:
        """Lenient: reconstruct dirty new/changed, handle deleted directly, then commit."""
        repos = self._repos
        if repos is None:
            raise ValueError("No repos available for flush")

        if self._reconstructor is not None:
            for model, _ in self._new:
                if model.dirty:
                    self._reconstructor.run(model)
            for model, _ in self._changed:
                if model.dirty:
                    self._reconstructor.run(model)

        # Lenient — skip resurrected, keep the rest to delete in the same transaction.
        surviving: list[tuple[DockbModel, dict[str, str]]] = []
        for model, parent_ids in self._deleted:
            if model.state != DataState.DELETED:
                self._auto_promote(model, parent_ids)
                continue
            surviving.append((model, parent_ids))
        self._deleted.clear()
        self._deleted.extend(surviving)

        self._persist(repos, lenient=True)

    def _auto_promote(self, model: DockbModel, parent_ids: dict[str, str]) -> None:
        """Move *model* from _deleted to the correct list based on current state."""
        target = {
            DataState.NEW: self._new,
            DataState.CHANGED: self._changed,
        }.get(model.state)
        if target is None:
            return  # _ or SYNC — just drop
        for lst in (self._new, self._changed, self._deleted):
            lst[:] = [(m, p) for m, p in lst if m is not model]
        target.append((model, parent_ids))

    def _clear(self) -> None:
        self._new.clear()
        self._changed.clear()
        self._deleted.clear()
