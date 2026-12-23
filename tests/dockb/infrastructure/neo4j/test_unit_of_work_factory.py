"""Tests for UnitOfWorkFactory."""

import threading
from typing import Any
from unittest.mock import MagicMock

import pytest

from dockb.infrastructure.neo4j.session_factory import SessionFactory
from dockb.infrastructure.neo4j.unit_of_work_factory import UnitOfWorkFactory
from dockb.models.base import DataState, DockbModel
from dockb.models.document import Document


@pytest.fixture
def repo() -> MagicMock:
    return MagicMock()


@pytest.fixture
def factory(repo: MagicMock) -> UnitOfWorkFactory:
    repos: dict[type[DockbModel], Any] = {Document: repo}
    return UnitOfWorkFactory(
        repos=repos,
        session_factory=MagicMock(spec=SessionFactory),
        reconstructor=MagicMock(),
    )


def _new_document(document_id: str) -> Document:
    document = Document(id=document_id)
    document.state = DataState.NEW
    return document


def _saved_ids(repo: MagicMock) -> list[list[str]]:
    """The document ids of each batch *repo* was asked to save, in call order."""
    return [[str(model.id) for model, _ in call.args[0]] for call in repo.save_many.call_args_list]


class TestSavesDoNotShareAUnitOfWork:
    def test_each_call_returns_a_new_unit_of_work(self, factory: UnitOfWorkFactory) -> None:
        assert factory.get_unit_of_work() is not factory.get_unit_of_work()

    def test_interleaved_saves_each_write_only_their_own_document(self, factory: UnitOfWorkFactory, repo: MagicMock) -> None:
        both_registered = threading.Barrier(2, timeout=5)
        errors: list[BaseException] = []

        def save(document_id: str) -> None:
            try:
                uow = factory.get_unit_of_work()
                uow.register(_new_document(document_id))
                both_registered.wait()
                uow.commit()
            except BaseException as exc:  # pylint: disable=broad-exception-caught
                errors.append(exc)

        threads = [threading.Thread(target=save, args=(document_id,)) for document_id in ("d1", "d2")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        assert not errors
        assert sorted(_saved_ids(repo)) == [["d1"], ["d2"]]

    def test_a_document_registered_during_another_commit_is_still_saved(self, factory: UnitOfWorkFactory, repo: MagicMock) -> None:
        late: list[Any] = []

        def register_another_save(_entries: object) -> None:
            if not late:
                late.append(factory.get_unit_of_work())
                late[0].register(_new_document("late"))

        repo.save_many.side_effect = register_another_save
        uow = factory.get_unit_of_work()
        uow.register(_new_document("first"))
        uow.commit()
        late[0].commit()
        assert _saved_ids(repo) == [["first"], ["late"]]

    def test_a_failed_save_is_not_written_by_the_next_one(self, factory: UnitOfWorkFactory, repo: MagicMock) -> None:
        repo.save_many.side_effect = [RuntimeError("boom"), None]
        failing = factory.get_unit_of_work()
        failing.register(_new_document("failed"))
        with pytest.raises(RuntimeError, match="boom"):
            failing.commit()
        following = factory.get_unit_of_work()
        following.register(_new_document("following"))
        following.commit()
        assert _saved_ids(repo) == [["failed"], ["following"]]


class TestUnitOfWorkFactoryConstructedUoW:
    def test_uow_has_reconstructor(self, factory: UnitOfWorkFactory) -> None:
        uow = factory.get_unit_of_work()
        assert uow._reconstructor is factory._reconstructor

    def test_uow_has_repos(self, factory: UnitOfWorkFactory) -> None:
        uow = factory.get_unit_of_work()
        assert uow._repos is factory._repos
