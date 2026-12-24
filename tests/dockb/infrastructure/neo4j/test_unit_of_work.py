"""Tests for UnitOfWork."""

from unittest.mock import MagicMock

import pytest
from neo4j.exceptions import TransientError

from dockb.infrastructure.neo4j.unit_of_work import UnitOfWork
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.repositories.document_repository import DocumentRepository


class FakeTransaction:  # pylint: disable=too-few-public-methods
    """A stand-in for a managed Neo4j transaction, recording commit or rollback."""

    def __init__(self) -> None:
        self.runs: list[tuple[str, object]] = []
        self.committed = False
        self.rolled_back = False

    def __enter__(self) -> "FakeTransaction":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        if exc_type is None:
            self.committed = True
        else:
            self.rolled_back = True
        return False

    def run(self, query: str, parameters: object = None, **_kwargs: object) -> None:
        self.runs.append((query, parameters))


class FakeSession:  # pylint: disable=too-few-public-methods
    """A stand-in for the shared session, handing out one transaction per begin."""

    def __init__(self) -> None:
        self.transactions: list[FakeTransaction] = []
        self.metadata: list[object] = []

    def begin_transaction(self, *_args: object, **kwargs: object) -> FakeTransaction:
        self.metadata.append(kwargs.get("metadata"))
        tx = FakeTransaction()
        self.transactions.append(tx)
        return tx


# ---------------------------------------------------------------------------
# register()
# ---------------------------------------------------------------------------


class TestUnitOfWorkRegister:
    def test_registers_new_model_with_parent_ids(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.NEW
        uow.register(model, document_id="d1")
        assert uow._new == [(model, {"document_id": "d1"})]

    def test_registers_changed_model(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.CHANGED
        uow.register(model)
        assert uow._changed == [(model, {})]

    def test_registers_deleted_model(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.DELETED
        uow.register(model)
        assert uow._deleted == [(model, {})]

    def test_skips_sync_model(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.SYNC
        uow.register(model)
        assert not uow._new
        assert not uow._changed
        assert not uow._deleted

    def test_skips_nothing_model(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState._
        uow.register(model)
        assert not uow._new
        assert not uow._changed
        assert not uow._deleted

    # ------------------------------------------------------------------
    # parent_id validation
    # ------------------------------------------------------------------

    def test_register_chapter_without_document_id_raises(self):
        uow = UnitOfWork()
        model = Chapter()
        model.state = DataState.NEW
        with pytest.raises(ValueError, match="Chapter requires parent_id 'document_id'"):
            uow.register(model)

    def test_register_chapter_with_document_id_succeeds(self):
        uow = UnitOfWork()
        model = Chapter()
        model.state = DataState.NEW
        uow.register(model, document_id="d1")
        assert uow._new == [(model, {"document_id": "d1"})]

    def test_register_paragraph_without_chapter_id_raises(self):
        uow = UnitOfWork()
        model = Paragraph()
        model.state = DataState.CHANGED
        with pytest.raises(ValueError, match="Paragraph requires parent_id 'chapter_id'"):
            uow.register(model)

    def test_register_paragraph_with_chapter_id_succeeds(self):
        uow = UnitOfWork()
        model = Paragraph()
        model.state = DataState.CHANGED
        uow.register(model, chapter_id="c1")
        assert uow._changed == [(model, {"chapter_id": "c1"})]

    def test_register_sentence_without_paragraph_id_raises(self):
        uow = UnitOfWork()
        model = Sentence()
        model.state = DataState.DELETED
        with pytest.raises(ValueError, match="Sentence requires parent_id 'paragraph_id'"):
            uow.register(model)

    def test_register_sentence_with_paragraph_id_succeeds(self):
        uow = UnitOfWork()
        model = Sentence()
        model.state = DataState.DELETED
        uow.register(model, paragraph_id="p1")
        assert uow._deleted == [(model, {"paragraph_id": "p1"})]

    def test_register_document_without_parent_ids_succeeds(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.NEW
        uow.register(model)
        assert uow._new == [(model, {})]

    def test_register_changed_sentence_without_paragraph_id_raises(self):
        uow = UnitOfWork()
        model = Sentence()
        model.state = DataState.CHANGED
        with pytest.raises(ValueError, match="Sentence requires parent_id 'paragraph_id'"):
            uow.register(model)

    def test_register_new_sentence_without_paragraph_id_raises(self):
        uow = UnitOfWork()
        model = Sentence()
        model.state = DataState.NEW
        with pytest.raises(ValueError, match="Sentence requires parent_id 'paragraph_id'"):
            uow.register(model)


# ---------------------------------------------------------------------------
# commit()
# ---------------------------------------------------------------------------


class TestUnitOfWorkCommit:
    def test_calls_repo_save_for_new(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.NEW
        repo = MagicMock()
        uow.register(model, document_id="d1")
        uow.commit({Document: repo})
        repo.save_many.assert_called_once_with([(model, {"document_id": "d1"})])

    def test_calls_repo_save_for_changed(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.CHANGED
        repo = MagicMock()
        uow.register(model)
        uow.commit({Document: repo})
        repo.save_many.assert_called_once_with([(model, {})])

    def test_calls_repo_save_for_deleted(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.DELETED
        repo = MagicMock()
        uow.register(model)
        uow.commit({Document: repo})
        repo.save_many.assert_called_once_with([(model, {})])

    def test_mixed_models_all_saved_to_correct_repos(self):
        # Separate mocks per model type verify dispatch by repos[type(model)]
        # Each model type has its own repository class (e.g. DocumentRepository, ChapterRepository)
        uow = UnitOfWork()
        doc = Document()
        doc.state = DataState.NEW
        chapter = Chapter()
        chapter.state = DataState.CHANGED
        doc_repo = MagicMock()
        ch_repo = MagicMock()
        uow.register(doc)
        uow.register(chapter, document_id="d1")
        uow.commit({Document: doc_repo, Chapter: ch_repo})
        doc_repo.save_many.assert_called_once_with([(doc, {})])
        ch_repo.save_many.assert_called_once_with([(chapter, {"document_id": "d1"})])

    def test_batches_each_type_in_registration_order(self):
        # Paragraphs and sentences registered parent-first must reach their own
        # repos as one ordered batch each, paragraphs before sentences.
        uow = UnitOfWork()
        paragraph = Paragraph()
        paragraph.state = DataState.NEW
        sentence = Sentence()
        sentence.state = DataState.NEW
        para_repo = MagicMock()
        sent_repo = MagicMock()
        uow.register(paragraph, chapter_id="c1", owner="acct-1")
        uow.register(sentence, paragraph_id="p1", owner="acct-1")
        uow.commit({Paragraph: para_repo, Sentence: sent_repo})
        para_repo.save_many.assert_called_once_with([(paragraph, {"chapter_id": "c1", "owner": "acct-1"})])
        sent_repo.save_many.assert_called_once_with([(sentence, {"paragraph_id": "p1", "owner": "acct-1"})])

    def test_writes_new_paragraphs_before_new_sentences_when_a_changed_paragraph_registers_first(self):
        # A save registers each changed paragraph (CHANGED) with its re-read sentences (NEW)
        # before the added paragraphs (NEW). The sentence Cypher MATCHes its paragraph, so
        # a sentence batch written before the paragraph batch would drop the added
        # paragraphs' sentences.
        uow = UnitOfWork()
        changed_paragraph = Paragraph()
        changed_paragraph.state = DataState.CHANGED
        changed_sentence = Sentence()
        changed_sentence.state = DataState.NEW
        added_paragraph = Paragraph()
        added_paragraph.state = DataState.NEW
        added_sentence = Sentence()
        added_sentence.state = DataState.NEW
        writes = MagicMock()
        uow.register(changed_paragraph, chapter_id="c1", owner="acct-1")
        uow.register(changed_sentence, paragraph_id=changed_paragraph.id, owner="acct-1")
        uow.register(added_paragraph, chapter_id="c1", owner="acct-1")
        uow.register(added_sentence, paragraph_id=added_paragraph.id, owner="acct-1")

        uow.commit({Paragraph: writes.paragraphs, Sentence: writes.sentences})

        written = [(name, [model for model, _ in call.args[0]]) for name, call in ((c[0].split(".")[0], c) for c in writes.mock_calls)]
        assert written == [
            ("paragraphs", [added_paragraph]),
            ("sentences", [changed_sentence, added_sentence]),
            ("paragraphs", [changed_paragraph]),
        ]

    def test_clears_lists_after_commit(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.NEW
        repo = MagicMock()
        uow.register(model)
        uow.commit({Document: repo})
        assert not uow._new
        assert not uow._changed
        assert not uow._deleted

    def test_does_not_clear_lists_on_failure(self):
        uow = UnitOfWork()
        model = Document()
        model.state = DataState.NEW
        repo = MagicMock()
        repo.save_many.side_effect = RuntimeError("fail")
        uow.register(model)
        with pytest.raises(RuntimeError):
            uow.commit({Document: repo})
        assert uow._new

    def test_commit_with_no_registered_models(self):
        uow = UnitOfWork()
        uow.commit({})

    def test_calls_repo_save_for_deleted_with_parent_ids(self):
        uow = UnitOfWork()
        model = Sentence()
        model.state = DataState.DELETED
        repo = MagicMock()
        uow.register(model, paragraph_id="p1")
        uow.commit({Sentence: repo})
        repo.save_many.assert_called_once_with([(model, {"paragraph_id": "p1"})])

    def test_commit_uses_stored_repos_when_none_passed(self):
        repo = MagicMock()
        uow = UnitOfWork(repos={Document: repo})
        model = Document()
        model.state = DataState.NEW
        uow.register(model)
        uow.commit()
        repo.save_many.assert_called_once_with([(model, {})])


# ---------------------------------------------------------------------------
# commit() inside one transaction
# ---------------------------------------------------------------------------


class TestUnitOfWorkTransaction:
    def test_commit_runs_every_batch_in_one_transaction(self):
        session = FakeSession()
        doc = Document()
        doc.state = DataState.NEW
        chapter = Chapter()
        chapter.state = DataState.NEW
        doc_repo = MagicMock()
        ch_repo = MagicMock()
        uow = UnitOfWork(session=session)
        uow.register(doc)
        uow.register(chapter, document_id="d1")
        uow.commit({Document: doc_repo, Chapter: ch_repo})

        assert len(session.transactions) == 1
        tx = session.transactions[0]
        assert tx.committed and not tx.rolled_back
        doc_repo.save_many.assert_called_once_with([(doc, {})], session=tx)
        ch_repo.save_many.assert_called_once_with([(chapter, {"document_id": "d1"})], session=tx)

    def test_commit_rolls_back_and_keeps_lists_when_a_batch_fails(self):
        session = FakeSession()
        doc = Document()
        doc.state = DataState.NEW
        chapter = Chapter()
        chapter.state = DataState.NEW
        doc_repo = MagicMock()
        ch_repo = MagicMock()
        ch_repo.save_many.side_effect = RuntimeError("boom")
        uow = UnitOfWork(session=session)
        uow.register(doc)
        uow.register(chapter, document_id="d1")
        with pytest.raises(RuntimeError, match="boom"):
            uow.commit({Document: doc_repo, Chapter: ch_repo})

        assert len(session.transactions) == 1
        assert session.transactions[0].rolled_back and not session.transactions[0].committed
        assert uow._new

    def test_a_deadlocked_commit_is_written_again_as_a_whole(self):
        session = FakeSession()
        document = Document(owner="acct-1", state=DataState.NEW)
        chapter = Chapter(state=DataState.NEW)
        doc_repo, ch_repo = MagicMock(), MagicMock()
        ch_repo.save_many.side_effect = [TransientError("deadlock"), None]
        uow = UnitOfWork(repos={Document: doc_repo, Chapter: ch_repo}, session=session)
        uow.register(document)
        uow.register(chapter, document_id="d1", owner="acct-1")
        uow.commit()

        assert len(session.transactions) == 2
        failed, written = session.transactions[0], session.transactions[1]
        assert failed.rolled_back and written.committed
        assert [call.kwargs["session"] for call in doc_repo.save_many.call_args_list] == [failed, written]
        assert doc_repo.save_many.call_args.args == ([(document, {})],)
        assert not uow._new

    def test_the_transaction_names_the_account_that_owns_the_models(self):
        document = Document(owner="acct-1", state=DataState.NEW)
        chapter = Chapter(state=DataState.DELETED)
        for model, parent_ids in ((document, {}), (chapter, {"document_id": "d1", "owner": "acct-1"})):
            session = FakeSession()
            uow = UnitOfWork(repos={Document: MagicMock(), Chapter: MagicMock()}, session=session)
            uow.register(model, **parent_ids)
            uow.commit()
            assert session.metadata == [{"owner": "acct-1"}]

    def test_refuses_models_of_two_accounts(self):
        session = FakeSession()
        uow = UnitOfWork(repos={Document: MagicMock()}, session=session)
        uow.register(Document(owner="acct-1", state=DataState.NEW))
        uow.register(Document(owner="acct-2", state=DataState.NEW))
        with pytest.raises(ValueError, match="one account"):
            uow.commit()
        assert not session.transactions

    def test_committing_nothing_opens_no_transaction(self):
        session = FakeSession()
        UnitOfWork(repos={Document: MagicMock()}, session=session).commit()
        assert not session.transactions

    def test_commit_derives_the_session_from_a_real_repository(self):
        session = FakeSession()
        doc = Document(id="d1", title="T", author="A", owner="acct-1")
        doc.state = DataState.NEW
        uow = UnitOfWork(repos={Document: DocumentRepository(session)})
        uow.register(doc)
        uow.commit()

        assert len(session.transactions) == 1
        assert session.transactions[0].committed
        assert session.transactions[0].runs

    def test_flush_pending_runs_deleted_and_rest_in_one_transaction(self):
        session = FakeSession()
        doc = Document()
        doc.state = DataState.DELETED
        chapter = Chapter()
        chapter.state = DataState.NEW
        doc_repo = MagicMock()
        ch_repo = MagicMock()
        uow = UnitOfWork(repos={Document: doc_repo, Chapter: ch_repo}, session=session)
        uow.register(doc)
        uow.register(chapter, document_id="d1")
        uow.flush_pending()

        assert len(session.transactions) == 1
        tx = session.transactions[0]
        assert tx.committed
        doc_repo.save.assert_called_once_with(doc, session=tx)
        ch_repo.save_many.assert_called_once_with([(chapter, {"document_id": "d1"})], session=tx)


# ---------------------------------------------------------------------------
# flush_pending()
# ---------------------------------------------------------------------------


class TestUnitOfWorkFlushPending:
    def test_reconstructs_dirty_new_models(self):
        reconstructor = MagicMock()
        uow = UnitOfWork(reconstructor=reconstructor, repos={Document: MagicMock()})
        model = Document()
        model.state = DataState.NEW
        model.dirty = True
        uow.register(model)
        uow.flush_pending()
        reconstructor.run.assert_called_once_with(model)

    def test_reconstructs_dirty_changed_models(self):
        reconstructor = MagicMock()
        uow = UnitOfWork(reconstructor=reconstructor, repos={Document: MagicMock()})
        model = Document()
        model.state = DataState.CHANGED
        model.dirty = True
        uow.register(model)
        uow.flush_pending()
        reconstructor.run.assert_called_once_with(model)

    def test_does_not_reconstruct_dirty_deleted_models(self):
        reconstructor = MagicMock()
        repo = MagicMock()
        uow = UnitOfWork(reconstructor=reconstructor, repos={Document: repo})
        model = Document()
        model.state = DataState.DELETED
        uow.register(model)
        model.dirty = True
        uow.flush_pending()
        reconstructor.run.assert_not_called()
        repo.save.assert_called_once_with(model)

    def test_skips_non_dirty_models(self):
        reconstructor = MagicMock()
        uow = UnitOfWork(reconstructor=reconstructor, repos={Document: MagicMock()})
        clean = Document()
        clean.state = DataState.NEW
        clean.dirty = False
        dirty = Document()
        dirty.state = DataState.NEW
        dirty.dirty = True
        uow.register(clean)
        uow.register(dirty)
        uow.flush_pending()
        assert reconstructor.run.call_count == 1

    def test_commits_after_reconstruction(self):
        reconstructor = MagicMock()
        repo = MagicMock()
        uow = UnitOfWork(reconstructor=reconstructor, repos={Document: repo})
        model = Document()
        model.state = DataState.NEW
        model.dirty = True
        uow.register(model)
        uow.flush_pending()
        repo.save_many.assert_called_once()

    def test_clears_lists_after_flush(self):
        reconstructor = MagicMock()
        uow = UnitOfWork(reconstructor=reconstructor, repos={Document: MagicMock()})
        model = Document()
        model.state = DataState.NEW
        model.dirty = True
        uow.register(model)
        uow.flush_pending()
        assert not uow._new
        assert not uow._changed
        assert not uow._deleted

    def test_flush_without_reconstructor_still_commits(self):
        uow = UnitOfWork(repos={Document: MagicMock()})
        model = Document()
        model.state = DataState.NEW
        model.dirty = False
        uow.register(model)
        uow.flush_pending()
        assert not uow._new

    def test_flush_without_repos_raises(self):
        uow = UnitOfWork(reconstructor=MagicMock())
        model = Document()
        model.state = DataState.NEW
        model.dirty = True
        uow.register(model)
        with pytest.raises(ValueError, match="No repos"):
            uow.flush_pending()

    def test_deleted_dirty_commit_fails_then_flush_succeeds(self):
        repo = MagicMock()
        reconstructor = MagicMock()
        uow = UnitOfWork(
            repos={Document: repo},
            reconstructor=reconstructor,
        )
        model = Document()
        model.state = DataState.DELETED
        uow.register(model)
        model.dirty = True
        with pytest.raises(ValueError, match="dirty"):
            uow.commit()
        reconstructor.run.assert_not_called()
        repo.save.assert_not_called()
        uow.flush_pending()
        reconstructor.run.assert_not_called()
        repo.save.assert_called_once_with(model)

    def test_deleted_dirty_and_changed_commit_fails_then_flush_succeeds(self):
        repo = MagicMock()
        reconstructor = MagicMock()
        reconstructor.run.side_effect = lambda m: setattr(m, "dirty", False)
        uow = UnitOfWork(
            repos={Document: repo},
            reconstructor=reconstructor,
        )
        model = Document()
        model.state = DataState.DELETED
        uow.register(model)
        model.dirty = True
        model.state = DataState.CHANGED
        uow.register(model)
        assert uow._changed == [(model, {})]
        assert uow._deleted == [(model, {})]
        with pytest.raises(ValueError, match="DELETED"):
            uow.commit()
        reconstructor.run.assert_not_called()
        repo.save.assert_not_called()
        save_states: list[tuple[object, bool]] = []

        def record(entries: list[tuple[object, dict[str, str]]]) -> None:
            model_, _ = entries[0]
            save_states.append((model_.state, model_.dirty))

        repo.save_many.side_effect = record
        uow.flush_pending()
        reconstructor.run.assert_called_once_with(model)
        assert save_states == [(DataState.CHANGED, False)]  # updated, not deleted


class TestUnitOfWorkCommitFlushWithDeleted:
    """Integration tests: commit() strict validation + flush_pending() lenient recovery."""

    def test_commit_fails_then_flush_deletes_dirty_deleted(self):
        repo = MagicMock()
        reconstructor = MagicMock()
        uow = UnitOfWork(
            repos={Document: repo},
            reconstructor=reconstructor,
        )
        model = Document()
        model.state = model.state  # (shut up linter)
        model.state = DataState.DELETED
        model.dirty = False
        uow.register(model)
        # Simulate concurrent edit that dirties the model after registration
        model.dirty = True
        # commit() is strict — raises on dirty DELETED
        with pytest.raises(ValueError, match="dirty"):
            uow.commit()
        # Lists survive the failed commit so flush_pending() can recover
        assert uow._deleted
        # flush_pending() is lenient — deletes even when dirty
        uow.flush_pending()
        repo.save.assert_called_once_with(model)

    def test_commit_fails_then_flush_updates_resurrected_deleted(self):
        repo = MagicMock()
        reconstructor = MagicMock()
        uow = UnitOfWork(
            repos={Document: repo},
            reconstructor=reconstructor,
        )
        model = Document()
        model.state = DataState.DELETED
        model.dirty = False
        uow.register(model)
        # Simulate resurrection + subsequent edit
        model.dirty = True
        model.state = DataState.CHANGED
        uow.register(model)  # re-register with new state
        # commit() is strict — stale _deleted entry fails validation
        with pytest.raises(ValueError, match="no longer DELETED"):
            uow.commit()
        # flush_pending() auto-promotes resurrected model and commits
        uow.flush_pending()
        # Model should have been updated, not deleted
        assert repo.save.call_count == 0
        repo.save_many.assert_called_once_with([(model, {})])
