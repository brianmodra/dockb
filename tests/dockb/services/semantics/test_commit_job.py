"""Tests for CommitJob."""

from unittest.mock import MagicMock

import pytest

from dockb.infrastructure.neo4j.unit_of_work import UnitOfWork
from dockb.infrastructure.neo4j.unit_of_work_factory import UnitOfWorkFactory
from dockb.models.base import DataState
from dockb.models.document import Document
from dockb.services.semantics.commit_job import CommitJob
from dockb.services.semantics.job import Job, JobStatus


class TestCommitJob:
    def test_is_a_job(self):
        factory = MagicMock(spec=UnitOfWorkFactory)
        job = CommitJob(factory)
        assert isinstance(job, Job)
        assert isinstance(job.id, str)
        assert job.status == JobStatus.QUEUED

    def test_registers_models_with_uow(self):
        factory = MagicMock(spec=UnitOfWorkFactory)
        uow = MagicMock(spec=UnitOfWork)
        factory.get_unit_of_work.return_value = uow
        job = CommitJob(factory)
        model = Document()
        model.state = DataState.NEW
        model.dirty = False
        job.add(model, document_id="d1")
        job.run()
        factory.get_unit_of_work.assert_called_once()
        uow.register.assert_called_once_with(model, document_id="d1")
        uow.commit.assert_called_once()

    def test_registers_multiple_models(self):
        factory = MagicMock(spec=UnitOfWorkFactory)
        uow = MagicMock(spec=UnitOfWork)
        factory.get_unit_of_work.return_value = uow
        job = CommitJob(factory)
        model1 = Document()
        model1.state = DataState.NEW
        model1.dirty = False
        model2 = Document()
        model2.state = DataState.CHANGED
        model2.dirty = False
        job.add(model1)
        job.add(model2, document_id="d2")
        job.run()
        assert uow.register.call_count == 2
        uow.commit.assert_called_once()

    def test_reconstructs_and_saves_a_model_edited_since_it_was_queued(self):
        reconstructor = MagicMock()
        reconstructor.run.side_effect = lambda model: setattr(model, "dirty", False)
        repo = MagicMock()
        saved_dirty: list[bool] = []
        repo.save_many.side_effect = lambda entries: saved_dirty.extend(model.dirty for model, _ in entries)
        factory = UnitOfWorkFactory(repos={Document: repo}, session_factory=MagicMock(), reconstructor=reconstructor)
        edited = Document()
        edited.state = DataState.CHANGED
        edited.dirty = True
        clean = Document()
        clean.state = DataState.CHANGED
        clean.dirty = False
        job = CommitJob(factory)
        job.add(edited)
        job.add(clean)
        job.run()
        reconstructor.run.assert_called_once_with(edited)
        repo.save_many.assert_called_once_with([(edited, {}), (clean, {})])
        assert saved_dirty == [False, False]

    def test_a_failed_job_leaves_nothing_for_the_next_one(self):
        repo = MagicMock()
        repo.save_many.side_effect = [RuntimeError("boom"), None]
        factory = UnitOfWorkFactory(repos={Document: repo}, session_factory=MagicMock(), reconstructor=None)
        failing, following = Document(), Document()
        for model in (failing, following):
            model.state = DataState.NEW
            model.dirty = False
        first, second = CommitJob(factory), CommitJob(factory)
        first.add(failing)
        second.add(following)
        with pytest.raises(RuntimeError, match="boom"):
            first.run()
        second.run()
        assert repo.save_many.call_args_list[1].args == ([(following, {})],)

    def test_commits_when_no_models_dirty(self):
        factory = MagicMock(spec=UnitOfWorkFactory)
        uow = MagicMock(spec=UnitOfWork)
        factory.get_unit_of_work.return_value = uow
        job = CommitJob(factory)
        model = Document()
        model.state = DataState.SYNC
        model.dirty = False
        job.add(model)
        job.run()
        uow.commit.assert_called_once()

    def test_add_accepts_variable_parent_ids(self):
        factory = MagicMock(spec=UnitOfWorkFactory)
        uow = MagicMock(spec=UnitOfWork)
        factory.get_unit_of_work.return_value = uow
        job = CommitJob(factory)
        model = Document()
        model.state = DataState.NEW
        model.dirty = False
        job.add(model, document_id="d1", chapter_id="c1")
        job.run()
        uow.register.assert_called_once_with(model, document_id="d1", chapter_id="c1")

    def test_add_can_be_called_multiple_times(self):
        factory = MagicMock(spec=UnitOfWorkFactory)
        uow = MagicMock(spec=UnitOfWork)
        factory.get_unit_of_work.return_value = uow
        job = CommitJob(factory)
        model1 = Document()
        model1.state = DataState.NEW
        model1.dirty = False
        model2 = Document()
        model2.state = DataState.CHANGED
        model2.dirty = False
        job.add(model1, document_id="d1")
        job.add(model2, document_id="d2")
        job.run()
        assert uow.register.call_count == 2

    def test_has_timeout_set(self):
        factory = MagicMock(spec=UnitOfWorkFactory)
        job = CommitJob(factory)
        assert job.timeout == 5.0
