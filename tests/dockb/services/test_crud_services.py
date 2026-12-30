"""Tests for CRUD service classes.

Services are tested in isolation: repositories and UnitOfWork are replaced
with lightweight stubs so the tests exercise only the service logic.
"""

from __future__ import annotations

# pylint: disable=too-many-lines
import re
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, call

import pytest

from dockb.exceptions import (
    ChapterAfterNotFoundError,
    ChapterCategoryMismatchError,
    ChapterNotFoundError,
    DocumentNotFoundError,
    DocumentOwnershipError,
    DuplicateTitleError,
    ParagraphNotFoundError,
    SnapshotError,
)
from dockb.infrastructure.document_store import DocumentStore, DocumentStoreFactory
from dockb.infrastructure.document_store.journal import Journal, JournalRecord
from dockb.infrastructure.document_store.store import DocumentMetadata
from dockb.infrastructure.markdown import front_matter
from dockb.models.base import DataState, DockbModel
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.formatting import FormatRun, Style
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.repositories.chapter_repository import SentenceTokens
from dockb.services.chapter_front_matter import CharacterAttributes
from dockb.services.crud_services import (
    ChapterService,
    DocumentService,
    ParagraphService,
    SentenceService,
)
from dockb.services.document_locks import DocumentLocks

_SETTINGS = ("nightly_attribution", "nightly_pov_analysis", "nightly_passage_index", "nightly_voice_analysis", "pov_suggestions")

# ---------------------------------------------------------------------------
# Stubs
# ---------------------------------------------------------------------------


class StubRepo:
    """In-memory repository stub for testing services."""

    def __init__(self) -> None:
        self._store: dict[str, DockbModel] = {}

    def load(self, model_id: str) -> DockbModel | None:
        return self._store.get(model_id)

    def list_all(self) -> list[dict[str, str]]:
        return [{"id": m.id, "title": getattr(m, "title", ""), "author": getattr(m, "author", "")} for m in self._store.values()]

    def list_by_parent(self, _parent_id: str) -> list[dict[str, str]]:
        return [{"id": m.id} for m in self._store.values()]

    def save(self, model: DockbModel, **_parent_ids: str) -> None:
        self._store[model.id] = model


class StubDocumentRepo(StubRepo):
    """Document repository stub that honours ownership the way the real one does.

    A document owned by somebody else reads as absent rather than raising, so a test
    that forgets to pass an owner cannot accidentally pass by reading another
    account's document.
    """

    def __init__(self) -> None:
        super().__init__()
        self.forbid_full_load = False
        self._word_counts: dict[tuple[str, str], int] = {}

    def _owned(self, model_id: str, owner: str) -> Document | None:
        model = self._store.get(model_id)
        if not isinstance(model, Document) or model.owner != owner:
            return None
        return model

    def load(self, model_id: str, owner: str) -> Document | None:  # type: ignore[override]  # pylint: disable=arguments-differ
        if self.forbid_full_load:
            raise AssertionError("full document load is forbidden on chapter paths")
        return self._owned(model_id, owner)

    def load_shell(self, model_id: str, owner: str) -> Document | None:  # type: ignore[override]
        model = self._owned(model_id, owner)
        if model is None:
            return None
        shell = Document(
            id=model.id,
            title=model.title,
            author=model.author,
            owner=model.owner,
            nightly_attribution=model.nightly_attribution,
            nightly_pov_analysis=model.nightly_pov_analysis,
            nightly_passage_index=model.nightly_passage_index,
            nightly_voice_analysis=model.nightly_voice_analysis,
            pov_suggestions=model.pov_suggestions,
            dialogue_quotes=model.dialogue_quotes,
            header_name=model.header_name,
            state=DataState.SYNC,
        )
        for chapter in model.chapters:
            shell.chapters.append(Chapter(id=chapter.id, state=DataState.SYNC))
        return shell

    def list_all(self, owner: str) -> list[dict[str, str]]:  # type: ignore[override]  # pylint: disable=arguments-differ
        return [
            {"id": m.id, "title": getattr(m, "title", ""), "author": getattr(m, "author", "")}
            for m in self._store.values()
            if isinstance(m, Document) and m.owner == owner
        ]

    def load_attrs(self, model_id: str, owner: str) -> dict[str, Any] | None:
        model = self._store.get(model_id)
        if not isinstance(model, Document) or model.owner != owner:
            return None
        return {
            "id": model.id,
            "title": model.title,
            "author": model.author,
            "narrative_perspective": model.narrative_perspective,
            "nightly_passage_index": model.nightly_passage_index,
            "nightly_voice_analysis": model.nightly_voice_analysis,
            "dialogue_quotes": model.dialogue_quotes,
        }

    def find_summary(self, model_id: str) -> dict[str, str | None] | None:
        model = self._store.get(model_id)
        if not isinstance(model, Document):
            return None
        return {"id": model.id, "title": model.title, "owner": model.owner or None}

    def count_words(self, model_id: str, owner: str) -> int | None:
        if self._owned(model_id, owner) is None:
            return None
        return self._word_counts.get((model_id, owner), 0)


class StubOwnedRepo(StubRepo):
    """A child repository stub that honours the account each node belongs to.

    Ownership is recorded per node with :meth:`own_as`, and a node nobody has claimed
    reads as visible to any account — the tests that care claim their nodes. This keeps
    a test which forgets to pass an owner from silently reading another account's text,
    and every scoped call is recorded in ``owner_calls`` so a service cannot quietly
    drop the account on its way to the repository.
    """

    def __init__(self) -> None:
        super().__init__()
        self._owner_of: dict[str, str] = {}
        self.owner_calls: list[tuple[str, str]] = []

    def own_as(self, model_id: str, owner: str) -> None:
        """Record that *model_id* belongs to *owner*."""
        self._owner_of[model_id] = owner

    def _seen_by(self, model_id: str, owner: str) -> bool:
        self.owner_calls.append((model_id, owner))
        return self._owner_of.get(model_id, owner) == owner

    def load(self, model_id: str, owner: str = "") -> Chapter | Paragraph | Sentence | None:  # type: ignore[override]  # pylint: disable=arguments-differ
        if not self._seen_by(model_id, owner):
            return None
        return super().load(model_id)


class StubChapterRepo(StubOwnedRepo):  # pylint: disable=too-many-instance-attributes
    def __init__(self) -> None:
        super().__init__()
        self._document_of: dict[str, str] = {}
        self._index_of: dict[str, int] = {}
        self._reorders: list[tuple[str, list[str]]] = []
        self._retitles: list[tuple[str, list[dict[str, str]]]] = []
        self._pov_lookups: list[tuple[str, list[str], str]] = []
        self._pov_matches: dict[tuple[str, ...], dict[str, str]] = {}
        self._pov_suggestions: dict[str, list[dict[str, str]]] = {}
        self._pov_ids_by_title: dict[str, str] = {}
        self._pov_titles_by_id: dict[str, str] = {}
        self._pov_suggestion_lookups: list[tuple[str, str, str]] = []
        self._pov_title_lookups: list[tuple[str, str, str]] = []
        self._pov_id_lookups: list[tuple[str, str, str]] = []

    def set_document(self, chapter_id: str, document_id: str) -> None:
        self._document_of[chapter_id] = document_id

    def set_index(self, chapter_id: str, index: int) -> None:
        self._index_of[chapter_id] = index

    def find_document_id(self, chapter_id: str, owner: str = "") -> str | None:
        if not self._seen_by(chapter_id, owner):
            return None
        return self._document_of.get(chapter_id)

    def list_for_display(self, document_id: str, owner: str = "") -> list[dict[str, object]]:
        return [dict(row) for row in self.list_by_document(document_id, owner)]

    def list_by_document(self, document_id: str, owner: str = "") -> list[dict[str, str | int]]:
        rows = [
            {
                "id": m.id,
                "title": m.title,
                "act": m.act,
                "category": m.category,
                "index": self._index_of.get(m.id, 0),
            }
            for m in self._store.values()
            if (m.id not in self._document_of or self._document_of[m.id] == document_id) and self._seen_by(m.id, owner)
        ]
        rows.sort(key=lambda row: int(row["index"]))
        return rows

    def reorder(self, document_id: str, ordered_ids: list[str], owner: str = "") -> None:  # pylint: disable=unused-argument
        self._reorders.append((document_id, list(ordered_ids)))

    def retitle(self, document_id: str, entries: list[dict[str, str]], owner: str = "") -> None:  # pylint: disable=unused-argument
        self._retitles.append((document_id, list(entries)))

    def find_character_by_name(self, document_id: str, words: list[str], owner: str = "") -> dict[str, str] | None:
        self._pov_lookups.append((document_id, list(words), owner))
        return self._pov_matches.get(tuple(word.lower() for word in words))

    def find_characters_containing(self, document_id: str, text: str, owner: str = "") -> list[dict[str, str]]:
        self._pov_suggestion_lookups.append((document_id, text, owner))
        return self._pov_suggestions.get(text.lower(), [])

    def find_character_id_by_title(self, document_id: str, title: str, owner: str = "") -> str | None:
        self._pov_title_lookups.append((document_id, title, owner))
        return self._pov_ids_by_title.get(title)

    def find_character_title(self, document_id: str, pov_id: str, owner: str = "") -> str | None:
        self._pov_id_lookups.append((document_id, pov_id, owner))
        return self._pov_titles_by_id.get(pov_id)


class _CountingChapterRepo(StubChapterRepo):
    """Counts chapter loads — each one costs a real repository a full graph read."""

    def __init__(self) -> None:
        super().__init__()
        self.load_calls: list[str] = []

    def load(self, model_id: str, owner: str = "") -> Chapter | None:
        self.load_calls.append(model_id)
        return super().load(model_id, owner)


class _RecordingScheduler:  # pylint: disable=too-few-public-methods
    """Captures scheduled mention jobs without running them."""

    def __init__(self) -> None:
        self.jobs: list[tuple[str, Any]] = []

    def schedule(self, chapter_id: str, make_job: Any) -> None:
        self.jobs.append((chapter_id, make_job))


class StubParagraphRepo(StubOwnedRepo):
    """The paragraph repository, and the chapter ids its writes go through.

    :meth:`own_as` records the account for either a paragraph or the chapter above it,
    which is the same claim the graph makes by walking to the document.
    """

    def owns_chapter(self, chapter_id: str, owner: str = "") -> bool:
        return self._seen_by(chapter_id, owner)

    def list_by_chapter(self, chapter_id: str, owner: str = "") -> list[dict[str, str]]:
        return [row for row in super().list_by_parent(chapter_id) if self._seen_by(row["id"], owner)]


class StubSentenceRepo(StubOwnedRepo):
    """The sentence repository, and the paragraph ids its writes go through."""

    def owns_paragraph(self, paragraph_id: str, owner: str = "") -> bool:
        return self._seen_by(paragraph_id, owner)

    def list_by_paragraph(self, paragraph_id: str, owner: str = "") -> list[dict[str, str]]:
        return [row for row in super().list_by_parent(paragraph_id) if self._seen_by(row["id"], owner)]


class StubUnitOfWork:
    """Captures registered models without touching Neo4j.

    When given a *repo*, a successful commit writes the registered models back into
    it, so a test that replays a journal sees the graph move as a real commit would.
    """

    def __init__(self, repo: StubRepo | None = None) -> None:
        self.registered: list[tuple[DockbModel, dict[str, str]]] = []
        self.committed = False
        self._repo = repo

    def register(self, model: DockbModel, **parent_ids: str) -> None:
        self.registered.append((model, parent_ids))

    def commit(self) -> None:
        self.committed = True
        if self._repo is not None:
            for model, _ in self.registered:
                self._repo._store[model.id] = model

    def flush_pending(self) -> None:
        self.committed = True


class StubUnitOfWorkFactory:  # pylint: disable=too-few-public-methods
    """Returns the same StubUnitOfWork every time."""

    def __init__(self, uow: StubUnitOfWork | None = None) -> None:
        self.uow = uow or StubUnitOfWork()

    def get_unit_of_work(self) -> StubUnitOfWork:
        return self.uow


@pytest.fixture()
def doc_repo() -> StubDocumentRepo:
    return StubDocumentRepo()


@pytest.fixture()
def git_identity(monkeypatch: pytest.MonkeyPatch) -> None:  # pylint: disable=unused-argument
    """Give git a commit identity without a repository or the machine's own config.

    An account directory is its own repository, created on first use, so a test
    cannot pre-configure one with ``git config``. The environment variables apply to
    every repository git creates below, which keeps these tests independent of whether
    the machine running them has a global identity.
    """
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@test.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@test.com")


def read_file(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# DocumentService
# ---------------------------------------------------------------------------


class StubPovAnalyses:  # pylint: disable=too-few-public-methods
    """Records whose analyses were removed."""

    def __init__(self, broken: bool = False) -> None:
        self.broken = broken
        self.deleted: list[str] = []

    def delete_pov_records(self, chapter_ids: list[str]) -> None:
        if self.broken:
            raise sqlite3.OperationalError("disk full")
        self.deleted.extend(chapter_ids)


class TestDocumentService:  # pylint: disable=too-many-public-methods
    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubDocumentRepo()
        self.uow = StubUnitOfWork()
        self.factory = StubUnitOfWorkFactory(self.uow)
        self.svc = DocumentService(uow_factory=self.factory, document_repo=self.repo)

    def _store(self, tmp_path) -> DocumentStore:
        return DocumentStore(base_dir=tmp_path, account_id=self._OWNER)

    def _service_with_store(self, tmp_path, nlp=None) -> DocumentService:
        """A service whose filesystem is this account's tree, and nobody else's."""
        return DocumentService(
            uow_factory=self.factory,
            document_repo=self.repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

    def test_list_all_empty(self) -> None:
        assert self.svc.list_all(owner=self._OWNER) == []

    def test_list_all_returns_summaries(self) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        result = self.svc.list_all(owner=self._OWNER)
        assert result == [{"id": "d1", "title": "T", "author": "A"}]

    def test_get_returns_none_when_missing(self) -> None:
        assert self.svc.get("nonexistent", owner=self._OWNER) is None

    def test_get_returns_document(self) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        result = self.svc.get("d1", owner=self._OWNER)
        assert result is doc

    def test_get_attrs_returns_document_properties(self) -> None:
        doc = Document(
            owner=self._OWNER,
            id="d1",
            title="T",
            author="A",
            state=DataState.SYNC,
            narrative_perspective="third_person_limited",
        )
        self.repo._store["d1"] = doc
        assert self.svc.get_attrs("d1", owner=self._OWNER) == {
            "id": "d1",
            "title": "T",
            "author": "A",
            "narrative_perspective": "third_person_limited",
            "nightly_passage_index": False,
            "nightly_voice_analysis": False,
            "dialogue_quotes": "double",
        }

    def test_get_attrs_returns_none_when_missing(self) -> None:
        assert self.svc.get_attrs("nonexistent", owner=self._OWNER) is None

    def test_get_info_returns_the_word_count(self) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        self.repo._word_counts[("d1", self._OWNER)] = 17
        assert self.svc.get_info("d1", owner=self._OWNER) == {"word_count": 17}

    def test_get_info_returns_none_when_missing(self) -> None:
        assert self.svc.get_info("nonexistent", owner=self._OWNER) is None

    def test_create_registers_new_document(self) -> None:
        doc = self.svc.create("d1", title="Faith", author="Paul", owner=self._OWNER)
        assert doc.id == "d1"
        assert doc.title == "Faith"
        assert doc.author == "Paul"
        assert doc.state == DataState.NEW
        assert self.uow.committed
        assert len(self.uow.registered) == 1
        assert self.uow.registered[0][0] is doc

    def test_create_document_no_parent_ids(self) -> None:
        self.svc.create("d1", title="T", author="A", owner=self._OWNER)
        assert self.uow.registered[0][1] == {}

    def test_create_stores_the_narrative_perspective(self) -> None:
        doc = self.svc.create("d1", title="T", author="A", owner=self._OWNER, narrative_perspective="first_person")
        assert doc.narrative_perspective == "first_person"

    def test_create_defaults_the_narrative_perspective_to_empty(self) -> None:
        doc = self.svc.create("d1", title="T", author="A", owner=self._OWNER)
        assert doc.narrative_perspective == ""

    @pytest.mark.parametrize("setting", _SETTINGS)
    def test_an_ai_setting_is_off_until_it_is_chosen(self, setting: str) -> None:
        doc = self.svc.create("d1", title="T", author="A", owner=self._OWNER)
        assert getattr(doc, setting) is False
        self.repo._store["d1"] = doc

        updated = self.svc.update("d1", title="T", author="A", owner=self._OWNER, **{setting: True})

        assert updated is not None
        settings = _SETTINGS
        assert [name for name in settings if getattr(updated, name)] == [setting]

    def test_create_rejects_an_unknown_narrative_perspective(self) -> None:
        with pytest.raises(ValueError, match="(?i)narrative perspective"):
            self.svc.create("d1", title="T", author="A", owner=self._OWNER, narrative_perspective="unknown")

        assert not self.uow.committed
        assert not self.uow.registered

    def test_create_rejects_exact_title_duplicate(self) -> None:
        existing = Document(owner=self._OWNER, id="d0", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d0"] = existing
        with pytest.raises(DuplicateTitleError):
            self.svc.create("d1", title="Faith", author="Paul", owner=self._OWNER)

    def test_create_rejects_case_insensitive_title_duplicate(self) -> None:
        existing = Document(owner=self._OWNER, id="d0", title="Linchpin", author="Paul", state=DataState.SYNC)
        self.repo._store["d0"] = existing
        with pytest.raises(DuplicateTitleError):
            self.svc.create("d1", title="linchPIN", author="Paul", owner=self._OWNER)

    def test_create_accepts_distinct_title(self) -> None:
        existing = Document(owner=self._OWNER, id="d0", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d0"] = existing
        doc = self.svc.create("d1", title="Hope", author="Paul", owner=self._OWNER)
        assert doc.id == "d1"
        assert self.uow.committed

    def test_two_accounts_may_each_hold_the_same_title(self) -> None:
        """A title is free in one account precisely because another account holds it."""
        self.svc.create("d1", title="Faith", author="Paul", owner=self._OWNER)
        other = DocumentService(uow_factory=self.factory, document_repo=self.repo)
        second = other.create("d2", title="Faith", author="Paul", owner="acct-2")

        assert second.owner == "acct-2"
        assert [model.owner for model, _ in self.uow.registered] == [self._OWNER, "acct-2"]

    def test_create_writes_document_metadata(self, tmp_path) -> None:
        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path)
        svc.create("d1", title="Faith", author="Paul", owner=self._OWNER)
        assert store.read_metadata("Faith") == DocumentMetadata(title="Faith", author="Paul")

    def test_create_writes_the_narrative_perspective_to_metadata(self, tmp_path) -> None:
        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path)
        svc.create("d1", title="Faith", author="Paul", owner=self._OWNER, narrative_perspective="first_person")
        assert store.read_metadata("Faith") == DocumentMetadata(title="Faith", author="Paul", narrative_perspective="first_person")

    def test_create_keeps_the_dialogue_quotes_in_the_graph_and_the_metadata(self, tmp_path) -> None:
        doc = self._service_with_store(tmp_path).create("d1", title="Faith", author="Paul", owner=self._OWNER, dialogue_quotes="single")

        assert doc.dialogue_quotes == "single"
        assert self._store(tmp_path).read_metadata("Faith").dialogue_quotes == "single"

    def test_create_keeps_the_header_name_in_the_graph_and_the_metadata(self, tmp_path) -> None:
        doc = self._service_with_store(tmp_path).create("d1", title="Faith", author="Paul", owner=self._OWNER, header_name="of Tarsus")

        assert doc.header_name == "of Tarsus"
        assert self._store(tmp_path).read_metadata("Faith").header_name == "of Tarsus"

    @pytest.mark.parametrize(("sent", "expected"), [(None, "single"), ("double", "double")])
    def test_create_uses_the_accounts_dialogue_quotes_when_none_are_given(self, sent, expected) -> None:
        svc = DocumentService(
            uow_factory=self.factory,
            document_repo=self.repo,
            new_document_quotes=lambda owner: "single" if owner == self._OWNER else "double",
        )

        assert svc.create("d1", title="Faith", author="Paul", owner=self._OWNER, dialogue_quotes=sent).dialogue_quotes == expected

    def test_create_uses_double_dialogue_quotes_when_none_are_given(self) -> None:
        assert self.svc.create("d1", title="Faith", author="Paul", owner=self._OWNER).dialogue_quotes == "double"

    def test_create_without_store_skips_metadata(self) -> None:
        doc = self.svc.create("d1", title="Faith", author="Paul", owner=self._OWNER)
        assert doc.id == "d1"
        assert self.uow.committed

    def test_create_rejects_a_blank_owner(self) -> None:
        """A document with no account has nowhere to keep its manuscript.

        It must be refused before the graph is touched: committing the node first and
        failing on the filesystem would leave a document no account can reach, with no
        tree -- exactly the stranded state the backfill command exists to repair.
        """
        with pytest.raises(DocumentOwnershipError):
            self.svc.create("d1", title="Faith", author="Paul", owner="")

        assert not self.uow.committed
        assert not self.uow.registered

    def test_create_rejects_a_whitespace_owner(self) -> None:
        with pytest.raises(DocumentOwnershipError):
            self.svc.create("d1", title="Faith", author="Paul", owner="   ")

        assert not self.uow.committed

    def test_create_rejects_a_blank_owner_before_a_store_is_touched(self, tmp_path) -> None:
        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path)

        with pytest.raises(DocumentOwnershipError):
            svc.create("d1", title="Faith", author="Paul", owner="")

        assert not store.document_exists("Faith")
        assert not list(tmp_path.iterdir())

    def test_create_rejects_a_blank_owner_even_without_a_store(self) -> None:
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, document_store_factory=None)

        with pytest.raises(DocumentOwnershipError):
            svc.create("d1", title="Faith", author="Paul", owner="")

        assert not self.uow.committed

    def test_open_returns_none_for_an_unowned_document(self) -> None:
        """Ownership is required to read, not merely to write."""
        doc = Document(owner="", id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc

        assert self.svc.open("d1", owner=self._OWNER) is None

    def test_open_returns_none_for_another_accounts_document(self) -> None:
        doc = Document(owner="acct-2", id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc

        assert self.svc.open("d1", owner=self._OWNER) is None

    def test_open_writes_nothing_for_another_accounts_document(self, tmp_path) -> None:
        doc = Document(owner="acct-2", id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path)

        assert svc.open("d1", owner=self._OWNER) is None
        assert not store.document_exists("Faith")
        assert not list(tmp_path.iterdir())

    def test_update_returns_none_for_another_accounts_document(self) -> None:
        doc = Document(owner="acct-2", id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc

        assert self.svc.update("d1", title="Hijacked", author="Mallory", owner=self._OWNER) is None
        assert doc.title == "Faith"
        assert not self.uow.committed

    def test_delete_returns_false_for_another_accounts_document(self) -> None:
        doc = Document(owner="acct-2", id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc

        assert self.svc.delete("d1", owner=self._OWNER) is False
        assert doc.state == DataState.SYNC
        assert not self.uow.committed

    def test_delete_leaves_another_accounts_tree_alone(self, tmp_path) -> None:
        other = DocumentStore(base_dir=tmp_path, account_id="acct-2")
        other.write_metadata("Faith", DocumentMetadata(title="Faith", author="Paul"))
        doc = Document(owner="acct-2", id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        svc = self._service_with_store(tmp_path)

        assert svc.delete("d1", owner=self._OWNER) is False
        assert other.document_exists("Faith")

    def test_open_materializes_missing_tree(self, tmp_path, nlp) -> None:
        from dockb.models.token import Token

        chapter = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Hello world.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        chapter.paragraphs.append(para)
        doc = Document(owner=self._OWNER, id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        doc.chapters.append(chapter)
        self.repo._store["d1"] = doc

        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path, nlp)

        opened = svc.open("d1", owner=self._OWNER)

        assert opened is doc
        assert store.read_metadata("Faith") == DocumentMetadata(title="Faith", author="Paul")
        assert store.chapter_exists("Faith", "", "Intro")
        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert "Hello world." in content
        result = subprocess.run(
            ["git", "log", "--format=%H"],
            cwd=str(store.account_dir()),
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0
        assert result.stdout.strip()

    @pytest.mark.parametrize("tree_exists", [True, False])
    @pytest.mark.usefixtures("git_identity")
    def test_open_writes_the_dialogue_quotes_to_metadata(self, tmp_path, nlp, tree_exists) -> None:
        self.repo._store["d1"] = Document(
            owner=self._OWNER, id="d1", title="Faith", author="Paul", state=DataState.SYNC, dialogue_quotes="single"
        )
        store = self._store(tmp_path)
        if tree_exists:
            store.write_metadata("Faith", DocumentMetadata(title="Faith", author="Paul"))

        self._service_with_store(tmp_path, nlp).open("d1", owner=self._OWNER)

        assert store.read_metadata("Faith").dialogue_quotes == "single"

    def test_open_writes_the_narrative_perspective_to_metadata(self, tmp_path, nlp) -> None:
        doc = Document(
            owner=self._OWNER,
            id="d1",
            title="Faith",
            author="Paul",
            narrative_perspective="second_person",
            state=DataState.SYNC,
        )
        self.repo._store["d1"] = doc
        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path, nlp)

        svc.open("d1", owner=self._OWNER)

        assert store.read_metadata("Faith") == DocumentMetadata(title="Faith", author="Paul", narrative_perspective="second_person")

    def test_open_materializes_the_pov_title_into_the_front_matter(self, tmp_path, nlp) -> None:
        from dockb.models.token import Token

        character = Chapter(id="k1", title="Karakas", category="Character", state=DataState.SYNC)
        chapter = Chapter(id="c1", title="Intro", pov="k1", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Hello world.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        chapter.paragraphs.append(para)
        doc = Document(owner=self._OWNER, id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        doc.chapters.append(chapter)
        doc.chapters.append(character)
        self.repo._store["d1"] = doc

        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path, nlp)
        svc.open("d1", owner=self._OWNER)

        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert "pov: Karakas" in content

    def test_open_materializes_a_dangling_pov_as_absent(self, tmp_path, nlp) -> None:
        from dockb.models.token import Token

        chapter = Chapter(id="c1", title="Intro", pov="ghost", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Hello world.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        chapter.paragraphs.append(para)
        doc = Document(owner=self._OWNER, id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        doc.chapters.append(chapter)
        self.repo._store["d1"] = doc

        store = self._store(tmp_path)
        svc = self._service_with_store(tmp_path, nlp)
        svc.open("d1", owner=self._OWNER)

        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert "pov:" not in content

    def test_open_does_not_overwrite_existing_tree(self, tmp_path, nlp) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        store = self._store(tmp_path)
        store.write_metadata("Faith", DocumentMetadata(title="Faith", author="Paul"))
        existing = store.chapter_file("Faith", "", "Intro")
        existing.parent.mkdir(parents=True, exist_ok=True)
        existing.write_text("hand edit\n")
        svc = self._service_with_store(tmp_path, nlp)

        svc.open("d1", owner=self._OWNER)

        assert store.read_chapter("Faith", "", "Intro") == "hand edit\n"

    def test_open_without_store_returns_document(self, nlp) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="Faith", author="Paul", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, document_store_factory=None, nlp=nlp)
        assert svc.open("d1", owner=self._OWNER) is doc

    def test_update_returns_none_when_missing(self) -> None:
        assert self.svc.update("nonexistent", "T", "A", self._OWNER) is None

    def test_update_modifies_attrs(self) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="Old", author="Old", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        result = self.svc.update("d1", title="New", author="New", owner=self._OWNER)
        assert result is doc
        assert doc.title == "New"
        assert doc.author == "New"
        assert doc.state == DataState.CHANGED
        assert self.uow.committed

    @pytest.mark.parametrize(("sent", "expected"), [("double", "double"), ("single", "single"), (None, "single")])
    def test_update_changes_the_dialogue_quotes_only_when_they_are_given(self, sent, expected) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC, dialogue_quotes="single")
        self.repo._store["d1"] = doc

        self.svc.update("d1", title="T", author="A", owner=self._OWNER, dialogue_quotes=sent)

        assert doc.dialogue_quotes == expected

    @pytest.mark.parametrize(("sent", "expected"), [("Berg", "Berg"), ("", ""), (None, "van der Berg")])
    def test_update_changes_the_header_name_only_when_it_is_given(self, sent, expected) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC, header_name="van der Berg")
        self.repo._store["d1"] = doc

        self.svc.update("d1", title="T", author="A", owner=self._OWNER, header_name=sent)

        assert doc.header_name == expected

    @pytest.mark.parametrize(("sent", "rechecks"), [("single", True), ("double", False), (None, False)])
    def test_a_changed_kind_of_dialogue_quotes_rechecks_the_document_once_it_is_saved(self, sent, rechecks) -> None:
        self.repo._store["d1"] = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        chapter_service = MagicMock()
        chapter_service.recheck_dialogue.side_effect = lambda *_args, **_kwargs: self.uow.committed or pytest.fail("not saved yet")
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, chapter_service=chapter_service)

        svc.update("d1", title="T", author="A", owner=self._OWNER, dialogue_quotes=sent)

        assert [call.args for call in chapter_service.recheck_dialogue.call_args_list] == ([("d1",)] if rechecks else [])

    @pytest.mark.parametrize(
        ("before", "after", "indexes"), [(False, True, True), (True, True, False), (True, False, False), (False, False, False)]
    )
    def test_turning_the_passage_index_on_schedules_the_whole_book_once_it_is_saved(self, before: bool, after: bool, indexes: bool) -> None:
        self.repo._store["d1"] = Document(
            owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC, nightly_passage_index=before
        )
        chapter_service = MagicMock()
        chapter_service.index_every_chapter.side_effect = lambda *_args, **_kwargs: self.uow.committed or pytest.fail("not saved yet")
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, chapter_service=chapter_service)

        svc.update("d1", title="T", author="A", owner=self._OWNER, nightly_passage_index=after)

        assert chapter_service.index_every_chapter.call_args_list == ([call("d1", owner=self._OWNER)] if indexes else [])

    def test_turning_the_passage_index_on_for_a_missing_document_schedules_nothing(self) -> None:
        chapter_service = MagicMock()
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, chapter_service=chapter_service)

        assert svc.update("d1", title="T", author="A", owner=self._OWNER, nightly_passage_index=True) is None
        chapter_service.index_every_chapter.assert_not_called()

    def test_changing_the_dialogue_quotes_of_a_missing_document_rechecks_nothing(self) -> None:
        chapter_service = MagicMock()
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, chapter_service=chapter_service)

        assert svc.update("d1", title="T", author="A", owner=self._OWNER, dialogue_quotes="single") is None
        chapter_service.recheck_dialogue.assert_not_called()

    def test_update_stores_the_narrative_perspective(self) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        result = self.svc.update(
            "d1",
            title="T",
            author="A",
            owner=self._OWNER,
            narrative_perspective="third_person_limited",
        )
        assert result is doc
        assert doc.narrative_perspective == "third_person_limited"

    def test_update_clears_the_narrative_perspective_when_empty(self) -> None:
        doc = Document(
            owner=self._OWNER,
            id="d1",
            title="T",
            author="A",
            state=DataState.SYNC,
            narrative_perspective="epistolary",
        )
        self.repo._store["d1"] = doc
        self.svc.update("d1", title="T", author="A", owner=self._OWNER)
        assert doc.narrative_perspective == ""

    def test_update_rejects_an_unknown_narrative_perspective(self) -> None:
        doc = Document(
            owner=self._OWNER,
            id="d1",
            title="T",
            author="A",
            state=DataState.SYNC,
            narrative_perspective="epistolary",
        )
        self.repo._store["d1"] = doc

        with pytest.raises(ValueError, match="(?i)narrative perspective"):
            self.svc.update("d1", title="T", author="A", owner=self._OWNER, narrative_perspective="unknown")

        assert doc.narrative_perspective == "epistolary"
        assert not self.uow.committed

    def test_update_rejects_title_taken_by_another_document(self) -> None:
        self.repo._store["d1"] = Document(owner=self._OWNER, id="d1", title="Alpha", author="A", state=DataState.SYNC)
        self.repo._store["d2"] = Document(owner=self._OWNER, id="d2", title="Beta", author="B", state=DataState.SYNC)
        with pytest.raises(DuplicateTitleError):
            self.svc.update("d2", title="ALPHA", author="B", owner=self._OWNER)

    def test_update_allows_title_case_change_of_own(self) -> None:
        self.repo._store["d1"] = Document(owner=self._OWNER, id="d1", title="Alpha", author="A", state=DataState.SYNC)
        result = self.svc.update("d1", title="alpha", author="A", owner=self._OWNER)
        assert result is not None
        assert result.title == "alpha"

    def test_update_renames_store_tree_when_title_changes(self, tmp_path) -> None:

        def git_status() -> str:
            return subprocess.run(
                ["git", "status", "--porcelain"], cwd=str(tmp_path), capture_output=True, text=True, check=False
            ).stdout.strip()

        store = self._store(tmp_path)
        store.write_metadata("T", DocumentMetadata(title="T", author="A"))
        store.write_chapter("T", "Act I", "Opening 1", "# body\n")
        store.git_commit("T", "materialize: doc")
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        svc = self._service_with_store(tmp_path)

        result = svc.update("d1", title="New", author="B", owner=self._OWNER)

        assert result is doc
        assert not store.document_exists("T")
        assert store.document_exists("New")
        assert store.read_metadata("New") == DocumentMetadata(title="New", author="B")
        assert store.chapter_exists("New", "Act I", "Opening 1")
        assert git_status() == ""

    def test_update_writes_the_narrative_perspective_to_metadata(self, tmp_path) -> None:
        store = self._store(tmp_path)
        store.write_metadata("T", DocumentMetadata(title="T", author="A"))
        store.git_commit("T", "materialize: doc")
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        svc = self._service_with_store(tmp_path)

        svc.update("d1", title="T", author="B", owner=self._OWNER, narrative_perspective="third_person_limited")

        assert store.read_metadata("T") == DocumentMetadata(title="T", author="B", narrative_perspective="third_person_limited")

    def test_update_author_only_writes_metadata(self, tmp_path) -> None:
        def git_status() -> str:
            return subprocess.run(
                ["git", "status", "--porcelain"], cwd=str(tmp_path), capture_output=True, text=True, check=False
            ).stdout.strip()

        store = self._store(tmp_path)
        store.write_metadata("T", DocumentMetadata(title="T", author="A"))
        store.git_commit("T", "materialize: doc")
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        svc = self._service_with_store(tmp_path)

        result = svc.update("d1", title="T", author="B", owner=self._OWNER)

        assert result is doc
        assert store.document_exists("T")
        assert store.read_metadata("T") == DocumentMetadata(title="T", author="B")
        assert git_status() == ""

    def test_open_refreshes_metadata_from_graph(self, tmp_path) -> None:
        store = self._store(tmp_path)
        store.write_metadata("T", DocumentMetadata(title="T", author="stale"))
        store.git_commit("T", "materialize: doc")
        doc = Document(owner=self._OWNER, id="d1", title="T", author="fresh", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        svc = self._service_with_store(tmp_path)

        assert svc.open("d1", owner=self._OWNER) is doc
        assert store.read_metadata("T") == DocumentMetadata(title="T", author="fresh")

    def test_delete_returns_false_when_missing(self) -> None:
        assert self.svc.delete("nonexistent", owner=self._OWNER) is False

    def test_delete_sets_state(self) -> None:
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        assert self.svc.delete("d1", owner=self._OWNER) is True
        assert doc.state == DataState.DELETED
        assert self.uow.committed

    @pytest.mark.parametrize("failure", [None, sqlite3.OperationalError("locked")])
    def test_delete_forgets_the_last_export_template_and_survives_a_failure_to(self, failure) -> None:
        self.repo._store["d1"] = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        choices = MagicMock()
        choices.forget_last_export_template.side_effect = failure
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, export_choices=choices)

        assert not svc.delete("d1", owner="somebody-else")
        choices.forget_last_export_template.assert_not_called()
        assert svc.delete("d1", owner=self._OWNER)
        choices.forget_last_export_template.assert_called_once_with("d1")

    def test_delete_forgets_the_pov_analyses_of_its_chapters(self) -> None:
        store = StubPovAnalyses()
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, pov_analyses=store)
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        doc.chapters.append(Chapter(id="c1", title="Ch1"))
        doc.chapters.append(Chapter(id="c2", title="Ch2"))
        self.repo._store["d1"] = doc

        svc.delete("d1", owner=self._OWNER)

        assert store.deleted == ["c1", "c2"]

    def test_delete_removes_store_tree_first(self, tmp_path) -> None:

        def git_status() -> str:
            return subprocess.run(
                ["git", "status", "--porcelain"], cwd=str(tmp_path), capture_output=True, text=True, check=False
            ).stdout.strip()

        store = self._store(tmp_path)
        store.write_metadata("T", DocumentMetadata(title="T", author="A"))
        doc = Document(owner=self._OWNER, id="d1", title="T", author="A", state=DataState.SYNC)
        self.repo._store["d1"] = doc
        svc = self._service_with_store(tmp_path)
        assert svc.delete("d1", owner=self._OWNER) is True
        assert not store.document_exists("T")
        assert doc.state == DataState.DELETED
        assert self.uow.committed
        assert git_status() == ""


# ---------------------------------------------------------------------------
# DocumentService — journaled rename and recovery
# ---------------------------------------------------------------------------


class TestDocumentRenameJournal:  # pylint: disable=too-many-public-methods
    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubDocumentRepo()
        self.uow = StubUnitOfWork(repo=self.repo)
        self.factory = StubUnitOfWorkFactory(self.uow)
        self.svc = DocumentService(uow_factory=self.factory, document_repo=self.repo)

    def _service(self, tmp_path) -> DocumentService:
        return DocumentService(
            uow_factory=self.factory,
            document_repo=self.repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

    def _seed(self, tmp_path, title: str = "Linchpin", author: str = "A") -> tuple[DocumentStore, Document]:
        """A document whose graph title and on-disk tree both say *title*."""
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_metadata(title, DocumentMetadata(title=title, author=author))
        store.write_chapter(title, "Act I", "Opening 1", "# body\n")
        store.git_commit(title, "materialize: doc")
        doc = Document(owner=self._OWNER, id="d1", title=title, author=author, state=DataState.SYNC)
        self.repo._store["d1"] = doc
        return store, doc

    def _journal_record(self, store, from_title="Linchpin", to_title="Wheels", *, op="document-rename", payload=None):
        record = JournalRecord(
            op=op,
            op_id="op-1",
            account_id=self._OWNER,
            document_id="d1",
            payload=payload if payload is not None else {"from": from_title, "to": to_title},
        )
        store.journal().write(record)
        return record

    def test_successful_rename_removes_the_record(self, tmp_path, git_identity, monkeypatch) -> None:  # pylint: disable=unused-argument
        store, doc = self._seed(tmp_path)
        svc = self._service(tmp_path)
        written: list[JournalRecord] = []
        original = Journal.write

        def capture(self, record):
            written.append(record)
            return original(self, record)

        monkeypatch.setattr(Journal, "write", capture)

        result = svc.update("d1", title="Wheels", author="A", owner=self._OWNER)

        assert [r.op for r in written] == ["document-rename"]
        assert result is doc
        assert not store.journal().pending()
        assert store.document_exists("Wheels")
        assert not store.document_exists("Linchpin")
        assert doc.title == "Wheels"
        assert self.uow.committed

    def test_author_only_update_writes_no_record(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        svc = self._service(tmp_path)

        svc.update("d1", title="Linchpin", author="B", owner=self._OWNER)

        assert not store.journal().pending()
        assert store.read_metadata("Linchpin") == DocumentMetadata(title="Linchpin", author="B")

    @pytest.mark.parametrize("new_title", ["Linchpin", "Wheels"])
    @pytest.mark.usefixtures("git_identity")
    def test_update_writes_the_dialogue_quotes_to_metadata(self, tmp_path, new_title) -> None:
        store, _ = self._seed(tmp_path)

        self._service(tmp_path).update("d1", title=new_title, author="A", owner=self._OWNER, dialogue_quotes="single")

        assert store.read_metadata(new_title).dialogue_quotes == "single"

    @pytest.mark.parametrize("new_title", ["Linchpin", "Wheels"])
    @pytest.mark.usefixtures("git_identity")
    def test_update_writes_the_header_name_to_metadata(self, tmp_path, new_title) -> None:
        store, _ = self._seed(tmp_path)

        self._service(tmp_path).update("d1", title=new_title, author="A", owner=self._OWNER, header_name="van der Berg")

        assert store.read_metadata(new_title).header_name == "van der Berg"

    def test_recovering_a_rename_keeps_the_documents_settings(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, doc = self._seed(tmp_path)
        doc.dialogue_quotes = "single"
        doc.header_name = "van der Berg"
        doc.nightly_attribution = doc.nightly_pov_analysis = doc.nightly_passage_index = True
        doc.nightly_voice_analysis = doc.pov_suggestions = True
        self._journal_record(store)

        self._service(tmp_path).recover()

        recovered = self.uow.registered[-1][0]
        assert recovered.dialogue_quotes == "single"
        assert recovered.nightly_attribution and recovered.nightly_pov_analysis
        assert recovered.nightly_passage_index and recovered.nightly_voice_analysis and recovered.pov_suggestions
        assert recovered.header_name == "van der Berg"
        assert store.read_metadata("Wheels").dialogue_quotes == "single"
        assert store.read_metadata("Wheels").header_name == "van der Berg"

    def test_rename_without_a_store_commits_the_graph_only(self) -> None:
        self.repo._store["d1"] = Document(owner=self._OWNER, id="d1", title="Linchpin", author="A", state=DataState.SYNC)

        self.svc.update("d1", title="Wheels", author="A", owner=self._OWNER)

        assert self.uow.committed

    def test_fs_failure_leaves_the_record_for_recovery(  # pylint: disable=unused-argument
        self, tmp_path, git_identity, monkeypatch
    ) -> None:
        store, _ = self._seed(tmp_path)
        svc = self._service(tmp_path)

        def boom(*_args, **_kwargs):
            raise SnapshotError("disk full")

        monkeypatch.setattr(DocumentStore, "rename_document", boom)
        with pytest.raises(SnapshotError):
            svc.update("d1", title="Wheels", author="A", owner=self._OWNER)

        pending = store.journal().pending()
        assert [r.op for r in pending] == ["document-rename"]
        assert pending[0].payload == {"from": "Linchpin", "to": "Wheels"}
        assert pending[0].document_id == "d1"
        assert pending[0].account_id == self._OWNER
        assert not self.uow.committed
        assert store.document_exists("Linchpin")

    def test_graph_failure_after_the_fs_rename_leaves_the_record(  # pylint: disable=unused-argument
        self, tmp_path, git_identity, monkeypatch
    ) -> None:
        store, _ = self._seed(tmp_path)
        svc = self._service(tmp_path)

        def boom():
            raise RuntimeError("neo4j down")

        monkeypatch.setattr(self.uow, "commit", boom)
        with pytest.raises(RuntimeError):
            svc.update("d1", title="Wheels", author="A", owner=self._OWNER)

        assert store.document_exists("Wheels")
        assert len(store.journal().pending()) == 1

    def test_final_metadata_failure_leaves_the_record(self, tmp_path, git_identity, monkeypatch) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        svc = self._service(tmp_path)
        original = DocumentStore.write_metadata

        def flaky(self, title, metadata):
            if metadata.author == "B":
                raise SnapshotError("disk full")
            return original(self, title, metadata)

        monkeypatch.setattr(DocumentStore, "write_metadata", flaky)
        with pytest.raises(SnapshotError):
            svc.update("d1", title="Wheels", author="B", owner=self._OWNER)

        assert store.document_exists("Wheels")
        assert len(store.journal().pending()) == 1

    def test_recover_replays_a_rename_from_the_start(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        self._journal_record(store)
        svc = self._service(tmp_path)

        warnings = svc.recover()

        assert not warnings
        assert store.document_exists("Wheels")
        assert not store.document_exists("Linchpin")
        assert not store.journal().pending()
        assert any(model.title == "Wheels" for model, _ in self.uow.registered)

    def test_recover_finishes_when_the_fs_already_moved(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        store.rename_document("Linchpin", "Wheels")
        self._journal_record(store)
        svc = self._service(tmp_path)

        warnings = svc.recover()

        assert not warnings
        assert store.document_exists("Wheels")
        assert not store.document_exists("Linchpin")
        assert not store.journal().pending()
        assert any(model.title == "Wheels" for model, _ in self.uow.registered)

    def test_recover_is_idempotent(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        self._journal_record(store)
        svc = self._service(tmp_path)

        svc.recover()
        second = svc.recover()

        assert not second
        assert store.document_exists("Wheels")
        assert not store.document_exists("Linchpin")
        assert not store.journal().pending()

    def test_recover_quarantines_an_unknown_operation(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        self._journal_record(store, op="mystery-op")
        svc = self._service(tmp_path)

        warnings = svc.recover()

        assert warnings
        assert (store.journal().directory / "quarantine" / "op-1.yaml").is_file()
        assert not store.journal().pending()

    def test_recover_quarantines_a_record_missing_its_payload(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        self._journal_record(store, payload={})
        svc = self._service(tmp_path)

        warnings = svc.recover()

        assert warnings
        assert (store.journal().directory / "quarantine" / "op-1.yaml").is_file()

    def test_recover_quarantines_an_ambiguous_rename(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        store.write_metadata("Wheels", DocumentMetadata(title="Wheels", author="A"))
        self._journal_record(store)
        svc = self._service(tmp_path)

        warnings = svc.recover()

        assert warnings
        assert (store.journal().directory / "quarantine" / "op-1.yaml").is_file()
        assert store.document_exists("Linchpin")
        assert store.document_exists("Wheels")

    def test_recover_renames_the_tree_when_the_document_is_gone(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        self.repo._store.clear()
        self._journal_record(store)
        svc = self._service(tmp_path)

        warnings = svc.recover()

        assert not warnings
        assert store.document_exists("Wheels")
        assert not store.document_exists("Linchpin")
        assert not store.journal().pending()
        assert not self.uow.registered

    def test_recover_quarantines_when_the_graph_step_fails(  # pylint: disable=unused-argument
        self, tmp_path, git_identity, monkeypatch
    ) -> None:
        store, _ = self._seed(tmp_path)
        self._journal_record(store)
        svc = self._service(tmp_path)

        def boom():
            raise RuntimeError("neo4j down")

        monkeypatch.setattr(self.uow, "commit", boom)

        warnings = svc.recover()

        assert warnings
        assert (store.journal().directory / "quarantine" / "op-1.yaml").is_file()
        assert not store.journal().pending()

    def test_recover_continues_after_a_failed_record(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _ = self._seed(tmp_path)
        self._journal_record(store, op="mystery-op")
        store.journal().write(
            JournalRecord(
                op="document-rename",
                op_id="op-2",
                account_id=self._OWNER,
                document_id="d1",
                payload={"from": "Linchpin", "to": "Wheels"},
            )
        )
        svc = self._service(tmp_path)

        warnings = svc.recover()

        assert len(warnings) == 1
        assert store.document_exists("Wheels")
        assert not store.document_exists("Linchpin")
        assert not store.journal().pending()

    def test_update_holds_the_exclusive_document_lock(self) -> None:
        self.repo._store["d1"] = Document(owner=self._OWNER, id="d1", title="Linchpin", author="A", state=DataState.SYNC)
        locks = _RecordingLocks()
        svc = DocumentService(uow_factory=self.factory, document_repo=self.repo, document_locks=locks)

        svc.update("d1", title="Wheels", author="A", owner=self._OWNER)

        assert locks.calls == ["d1"]

    def test_recover_without_a_store_returns_no_warnings(self) -> None:
        assert not self.svc.recover()


class _RecordingLocks(DocumentLocks):
    """A lock registry that records acquisitions instead of blocking."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []
        self.shared_calls: list[str] = []

    @contextmanager
    def exclusive(self, document_id: str) -> Iterator[None]:  # type: ignore[override]
        self.calls.append(document_id)
        yield

    @contextmanager
    def shared(self, document_id: str) -> Iterator[None]:  # type: ignore[override]
        self.shared_calls.append(document_id)
        yield


# ---------------------------------------------------------------------------
# ChapterService
# ---------------------------------------------------------------------------


class TestChapterService:  # pylint: disable=too-many-public-methods,too-many-locals
    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubChapterRepo()
        self.doc_repo = StubDocumentRepo()
        self.uow = StubUnitOfWork()
        self.factory = StubUnitOfWorkFactory(self.uow)
        self.svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
        )

    def _store(self, tmp_path) -> DocumentStore:
        """The store for the account under test -- the only tree this class may write."""
        return DocumentStore(base_dir=tmp_path, account_id=self._OWNER)

    def _service_with_store(self, tmp_path, nlp=None, doc_repo=None) -> ChapterService:
        return ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo if doc_repo is not None else self.doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

    def _own_document(self, document_id: str = "d1", title: str = "Faith") -> Document:
        """Register a document owned by this class's account, as a chapter needs one."""
        doc = Document(id=document_id, title=title, author="Paul", owner=self._OWNER, state=DataState.SYNC)
        self.doc_repo._store[document_id] = doc
        self.repo.set_document(next((ch.id for ch in self.repo._store.values()), ""), document_id)
        return doc

    def test_create_registers_new_chapter(self) -> None:
        self._own_document()
        ch = self.svc.create("c1", title="Intro", document_id="d1", owner=self._OWNER)
        assert ch.id == "c1"
        assert ch.title == "Intro"
        assert ch.state == DataState.NEW
        assert self.uow.committed
        assert self.uow.registered[0][1] == {"document_id": "d1", "index": "0", "owner": self._OWNER}

    def test_match_character_finds_the_character_by_its_name_words(self) -> None:
        self.repo._pov_matches[("kiral", "karakas")] = {"id": "k1", "title": "Karakas"}

        assert self.svc.match_character("d1", "  Kiral-Karakas ", owner=self._OWNER) == {"id": "k1", "title": "Karakas"}
        assert self.repo._pov_lookups == [("d1", ["kiral", "karakas"], self._OWNER)]

    def test_match_character_answers_none_for_a_partial_name_without_suggesting(self) -> None:
        self.repo._pov_suggestions["Kir"] = [{"id": "k1", "title": "Karakas"}]

        assert self.svc.match_character("d1", "Kir", owner=self._OWNER) is None
        assert not self.repo._pov_suggestion_lookups

    def test_match_character_does_not_look_up_a_blank_name(self) -> None:
        assert self.svc.match_character("d1", "   ", owner=self._OWNER) is None
        assert not self.repo._pov_lookups

    def test_list_by_document_returns_the_display_rows(self) -> None:
        rows = [{"id": "c1", "title": "Ch1", "word_count": 12, "pov_id": "k1", "mentions": ["k1"]}]
        self.repo.list_for_display = lambda document_id, owner: rows if (document_id, owner) == ("doc1", self._OWNER) else []

        assert self.svc.list_by_document("doc1", owner=self._OWNER) == [{**rows[0], "spoken": []}]

    def test_list_by_document_adds_each_chapters_chosen_speakers(self) -> None:
        rows = [{"id": "c1", "title": "Ch1"}, {"id": "c2", "title": "Ch2"}]
        self.repo.list_for_display = lambda document_id, owner: [dict(row) for row in rows]
        sentence_repo = MagicMock()
        pronoun = SpeakerEdge(character_id="k2", title="John", method="gender", confidence=0.8)
        manual = SpeakerEdge(character_id="k1", title="Mary", method="manual", confidence=1.0)
        sentence_repo.list_document_utterances.return_value = {
            "c1": [UtteranceRecord(id="u1", paragraph_id="p1", ordinal=1, text="Hi.", text_hash="abcd", edges=(pronoun, manual))]
        }
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            mentions_sentence_repo=sentence_repo,
        )

        result = svc.list_by_document("doc1", owner=self._OWNER)

        sentence_repo.list_document_utterances.assert_called_once_with("doc1", owner=self._OWNER)
        assert result == [{"id": "c1", "title": "Ch1", "spoken": ["k1"]}, {"id": "c2", "title": "Ch2", "spoken": []}]

    def test_list_by_document_without_a_sentence_repository_speaks_for_nobody(self) -> None:
        self.repo.list_for_display = lambda document_id, owner: [{"id": "c1", "title": "Ch1"}]

        assert self.svc.list_by_document("doc1", owner=self._OWNER) == [{"id": "c1", "title": "Ch1", "spoken": []}]

    def test_list_by_document_empty(self) -> None:
        assert self.svc.list_by_document("doc1", owner=self._OWNER) == []

    def test_list_by_document_returns_summaries(self) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_index("c1", 2)
        result = self.svc.list_by_document("doc1", owner=self._OWNER)
        assert result == [{"id": "c1", "title": "Ch1", "act": "", "category": "Chapter", "index": 2, "spoken": []}]

    def test_get_returns_none_when_missing(self) -> None:
        assert self.svc.get("nonexistent", owner=self._OWNER) is None

    def test_get_returns_chapter(self) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        assert self.svc.get("c1", owner=self._OWNER) is ch

    def test_create_defaults_category_chapter(self) -> None:
        self._own_document()
        ch = self.svc.create("c1", title="Intro", document_id="d1", owner=self._OWNER)
        assert ch.category == "Chapter"

    def test_create_with_category_sets_category_on_chapter(self) -> None:
        self._own_document()
        ch = self.svc.create("c1", title="Intro", document_id="d1", category="Character", owner=self._OWNER)
        assert ch.category == "Character"

    def test_create_without_after_places_first(self) -> None:
        self._own_document()
        self.svc.create("c1", title="Intro", document_id="d1", after_chapter_id=None, owner=self._OWNER)
        assert self.uow.registered[0][1] == {"document_id": "d1", "index": "0", "owner": self._OWNER}

    def test_create_after_chapter_uses_next_index(self) -> None:
        self._own_document()
        first = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = first
        self.repo.set_index("c1", 0)

        self.svc.create("c2", title="Ch2", document_id="d1", after_chapter_id="c1", owner=self._OWNER)

        assert self.uow.registered[0][1] == {"document_id": "d1", "index": "1", "owner": self._OWNER}

    def test_create_after_middle_chapter_uses_next_index(self) -> None:
        self._own_document()
        self.repo._store["c1"] = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo.set_index("c1", 1)
        self.repo._store["c3"] = Chapter(id="c3", title="Ch3", state=DataState.SYNC)
        self.repo.set_index("c3", 2)

        self.svc.create("c2", title="Ch2", document_id="d1", after_chapter_id="c1", owner=self._OWNER)

        assert self.uow.registered[0][1] == {"document_id": "d1", "index": "2", "owner": self._OWNER}

    def test_create_adopts_the_act_of_the_chapter_it_follows(self) -> None:
        self._own_document()
        self.repo._store["c1"] = Chapter(id="c1", title="Ch1", act="Act II", state=DataState.SYNC)
        self.repo.set_index("c1", 0)

        ch = self.svc.create("c2", title="Ch2", document_id="d1", after_chapter_id="c1", owner=self._OWNER)

        assert ch.act == "Act II"

    def test_create_first_adopts_the_act_of_the_chapter_it_precedes(self) -> None:
        self._own_document()
        self.repo._store["c1"] = Chapter(id="c1", title="Ch1", act="Act I", state=DataState.SYNC)
        self.repo.set_index("c1", 0)

        ch = self.svc.create("c2", title="Ch2", document_id="d1", owner=self._OWNER)

        assert ch.act == "Act I"

    def test_create_does_not_adopt_the_act_of_another_category(self) -> None:
        self._own_document()
        self.repo._store["c1"] = Chapter(id="c1", title="Ch1", act="Act I", state=DataState.SYNC)
        self.repo.set_index("c1", 0)

        ch = self.svc.create("c2", title="Tobi", document_id="d1", after_chapter_id="c1", category="Character", owner=self._OWNER)

        assert ch.act == ""

    def test_create_character_stores_its_details(self) -> None:
        self._own_document()
        ch = self.svc.create(
            "c1",
            title="Tobi Smith",
            document_id="d1",
            category="Character",
            owner=self._OWNER,
            first_name="Tobi",
            surname="Smith",
            age=32,
            location="Leeds",
            gender="male",
        )
        assert (ch.first_name, ch.surname, ch.age, ch.location, ch.gender) == ("Tobi", "Smith", 32, "Leeds", "male")

    def test_word_frequency_reports_on_the_documents_sentences(self) -> None:
        sentence = SentenceTokens("c1", "p1", [["eyes", "", "NOUN", None]])
        read = MagicMock(return_value=[sentence, sentence])
        self.repo.list_sentence_tokens = read  # type: ignore[attr-defined]
        self.repo.list_characters = MagicMock(return_value=[])  # type: ignore[attr-defined]
        report = self.svc.word_frequency("d1", owner=self._OWNER)
        read.assert_called_once_with("d1", self._OWNER)
        assert report is not None
        assert report["phrases"][0] == [{"text": "eyes", "count": 2}]
        assert report["close_repeats"] == [{"text": "eyes", "count": 2}]

    def test_word_frequency_counts_the_paragraphs_each_character_is_in(self) -> None:
        self.repo.list_sentence_tokens = MagicMock(return_value=[])  # type: ignore[attr-defined]
        self.repo.list_characters = MagicMock(  # type: ignore[attr-defined]
            return_value=[Chapter(id="k1", title="Mary", category="Character")]
        )
        mentions_repo, sentence_repo = MagicMock(), MagicMock()
        mentions_repo.document_mentions.return_value = {"p1": ["k1"]}
        mary = SpeakerEdge(character_id="k1", title="Mary", method="name", confidence=1.0)
        sentence_repo.list_document_utterances.return_value = {
            "c1": [UtteranceRecord(id="u1", paragraph_id="p2", ordinal=1, text="Hi.", text_hash="abcd", edges=(mary,))]
        }
        sentence_repo.manuscript_paragraph_utterances.return_value = {"p1": [], "p2": ["u1"]}
        self.svc._mentions_repo = mentions_repo
        self.svc._mentions_sentence_repo = sentence_repo

        report = self.svc.word_frequency("d1", owner=self._OWNER)

        assert report is not None
        assert report["characters"] == [{"character_id": "k1", "title": "Mary", "paragraphs": 2, "mentioned": 1, "speaks": 1}]
        mentions_repo.document_mentions.assert_called_once_with("d1", self._OWNER)
        sentence_repo.list_document_utterances.assert_called_once_with("d1", owner=self._OWNER)
        sentence_repo.manuscript_paragraph_utterances.assert_called_once_with("d1", owner=self._OWNER)

    def test_word_frequency_of_an_absent_document_is_none(self) -> None:
        self.repo.list_sentence_tokens = MagicMock(return_value=None)  # type: ignore[attr-defined]
        assert self.svc.word_frequency("d1", owner=self._OWNER) is None

    def test_chapters_with_words_asks_the_repository_with_the_word_pattern(self) -> None:
        def find(document_id: str, pattern: str, owner: str) -> list[str]:
            return [f"{document_id}|{pattern}|{owner}"]

        self.repo.find_chapters_matching = find  # type: ignore[attr-defined]
        expected = r"d1|(?isu).*(?<![\p{L}\p{N}])the[\p{L}\p{N}]*\s+cat.*|acct-1"
        assert self.svc.chapters_with_words("d1", "the  cat", owner=self._OWNER) == [expected]

    def test_chapters_with_blank_words_is_none(self) -> None:
        assert self.svc.chapters_with_words("d1", "  ", owner=self._OWNER) is None

    def test_create_after_unknown_chapter_raises(self) -> None:
        self._own_document()
        with pytest.raises(ChapterAfterNotFoundError):
            self.svc.create("c2", title="Ch2", document_id="d1", after_chapter_id="ghost", owner=self._OWNER)

    def test_create_rejects_case_insensitive_duplicate_title_in_document(self) -> None:
        self._own_document()
        self.repo._store["c1"] = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo.set_document("c1", "d1")
        with pytest.raises(DuplicateTitleError):
            self.svc.create("c2", title="INTRO", document_id="d1", owner=self._OWNER)

    def test_create_allows_same_title_in_other_document(self) -> None:
        self._own_document("d1")
        self._own_document("d2")
        self.repo._store["c1"] = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo.set_document("c1", "d1")
        ch = self.svc.create("c2", title="Intro", document_id="d2", owner=self._OWNER)
        assert ch.id == "c2"

    def test_create_materializes_empty_chapter_file(self, tmp_path, doc_repo) -> None:
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        svc.create("c1", title="Intro", document_id="d1", owner=self._OWNER)

        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert content.startswith("---")
        assert "id: c1" in content
        assert "title: Intro" in content
        assert "data-par-id" not in content

    def test_create_materializes_character_chapter_under_characters_dir(self, tmp_path, doc_repo) -> None:
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        svc.create("c1", title="Dramatis", document_id="d1", category="Character", owner=self._OWNER)

        assert store.chapter_file("Faith", "", "Dramatis", category="Character").is_file()
        content = store.read_chapter("Faith", "", "Dramatis", category="Character")
        assert content is not None
        assert "category: Character" in content

    def test_create_writes_character_details_to_front_matter(self, tmp_path, doc_repo) -> None:
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = self._service_with_store(tmp_path, doc_repo=doc_repo)

        svc.create(
            "c1",
            title="Tobi Smith",
            document_id="d1",
            category="Character",
            owner=self._OWNER,
            first_name="Tobi",
            surname="Smith",
            age=32,
            location="Leeds",
            gender="male",
        )

        content = store.read_chapter("Faith", "", "Tobi Smith", category="Character")
        assert content is not None
        for line in ("first_name: Tobi", "surname: Smith", "age: 32", "location: Leeds", "gender: male"):
            assert line in content

    def test_update_modifies_title(self) -> None:
        ch = Chapter(id="c1", title="Old", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        result = self.svc.update("c1", title="New", owner=self._OWNER)
        assert result is ch
        assert ch.title == "New"
        assert ch.state == DataState.CHANGED

    def test_update_renames_store_file_when_title_changes(self, tmp_path) -> None:

        def git_status() -> str:
            return subprocess.run(
                ["git", "status", "--porcelain"], cwd=str(store.account_dir()), capture_output=True, text=True, check=False
            ).stdout.strip()

        ch = Chapter(id="c1", title="Old", act="Act I", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo = StubDocumentRepo()
        doc_repo._store["d1"] = Document(id="d1", title="T", author="A", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("T", "Act I", "Old", "---\ntitle: Old\n---\n\n# body\n")
        store.git_commit("T", "materialize: doc")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        result = svc.update("c1", title="New", owner=self._OWNER)

        assert result is ch
        assert ch.title == "New"
        assert ch.state == DataState.CHANGED
        assert not store.chapter_exists("T", "Act I", "Old")
        content = store.read_chapter("T", "Act I", "New")
        assert content is not None
        assert "title: New" in content
        assert git_status() == ""

    def test_update_rejects_duplicate_title_in_document(self) -> None:
        self.repo._store["c1"] = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo.set_document("c1", "d1")
        self.repo._store["c2"] = Chapter(id="c2", title="Body", state=DataState.SYNC)
        self.repo.set_document("c2", "d1")
        with pytest.raises(DuplicateTitleError):
            self.svc.update("c2", title="intro", owner=self._OWNER)

    def test_update_allows_same_title_in_other_document(self) -> None:
        self.repo._store["c1"] = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo.set_document("c1", "d1")
        self.repo._store["c2"] = Chapter(id="c2", title="Intro", state=DataState.SYNC)
        self.repo.set_document("c2", "d2")
        result = self.svc.update("c2", title="Intro", owner=self._OWNER)
        assert result is not None
        assert result.title == "Intro"

    # -- renumber -----------------------------------------------------------

    def _seed_numbered(self, *rows: tuple[str, str, str, int]) -> None:
        """Seed chapters as (id, title, act, index), all category Chapter."""
        for chapter_id, title, act, index in rows:
            self.repo._store[chapter_id] = Chapter(id=chapter_id, title=title, act=act, state=DataState.SYNC)
            self.repo.set_index(chapter_id, index)

    def test_renumber_numbers_every_act_chapter_globally_in_index_order(self) -> None:
        self._own_document()
        self._seed_numbered(
            ("c1", "Prologue 0", "Act I", 0),
            ("c2", "Setup 5b", "Act I", 1),
            ("c3", "Debate 16", "Act II", 2),
        )

        result = self.svc.renumber("d1", owner=self._OWNER)

        assert result == [
            {"id": "c1", "old_title": "Prologue 0", "new_title": "Prologue 1"},
            {"id": "c2", "old_title": "Setup 5b", "new_title": "Setup 2"},
            {"id": "c3", "old_title": "Debate 16", "new_title": "Debate 3"},
        ]
        assert self.repo._retitles == [
            (
                "d1",
                [
                    {"id": "c1", "title": "Prologue 1"},
                    {"id": "c2", "title": "Setup 2"},
                    {"id": "c3", "title": "Debate 3"},
                ],
            )
        ]

    def test_renumber_leaves_characters_alone_and_does_not_count_them(self) -> None:
        self._own_document()
        self._seed_numbered(("c1", "Opening 1", "Act I", 0))
        self.repo._store["k1"] = Chapter(id="k1", title="Veronica", category="Character", state=DataState.SYNC)
        self.repo.set_index("k1", 1)

        result = self.svc.renumber("d1", owner=self._OWNER)

        assert result == []
        assert not self.repo._retitles
        assert self.repo._store["k1"].title == "Veronica"

    def test_renumber_appends_a_number_to_an_unnumbered_title(self) -> None:
        self._own_document()
        self._seed_numbered(("c1", "Prologue", "Act I", 0))

        result = self.svc.renumber("d1", owner=self._OWNER)

        assert result == [{"id": "c1", "old_title": "Prologue", "new_title": "Prologue 1"}]

    def test_renumber_can_start_from_zero(self) -> None:
        self._own_document()
        self._seed_numbered(
            ("c1", "Opening 1", "Act I", 0),
            ("c2", "Setup 2", "Act I", 1),
        )

        result = self.svc.renumber("d1", owner=self._OWNER, start=0)

        assert result == [
            {"id": "c1", "old_title": "Opening 1", "new_title": "Opening 0"},
            {"id": "c2", "old_title": "Setup 2", "new_title": "Setup 1"},
        ]
        assert self.repo._retitles == [
            (
                "d1",
                [{"id": "c1", "title": "Opening 0"}, {"id": "c2", "title": "Setup 1"}],
            )
        ]

    def test_renumber_skips_chapters_whose_title_is_already_right(self) -> None:
        self._own_document()
        self._seed_numbered(("c1", "Prologue 1", "Act I", 0))

        assert self.svc.renumber("d1", owner=self._OWNER) == []
        assert not self.repo._retitles

    def test_renumber_refuses_a_duplicate_of_a_character_title(self) -> None:
        self._own_document()
        self._seed_numbered(("c1", "Debate 16", "Act I", 0))
        self.repo._store["k1"] = Chapter(id="k1", title="DEBATE 1", category="Character", state=DataState.SYNC)
        self.repo.set_index("k1", 1)

        with pytest.raises(DuplicateTitleError):
            self.svc.renumber("d1", owner=self._OWNER)
        assert not self.repo._retitles

    def test_set_pov_clears_when_the_name_is_empty(self) -> None:
        self._own_document()
        chapter = Chapter(id="c1", title="Opening 1", pov="k1", state=DataState.SYNC)
        self.repo._store["c1"] = chapter
        self.repo.set_document("c1", "d1")

        result = self.svc.set_pov("c1", "  ", owner=self._OWNER)

        assert result == {"applied": True, "pov": None, "warning": None}
        assert chapter.pov == ""
        assert self.uow.registered

    def test_set_pov_applies_a_matched_character(self, tmp_path) -> None:
        chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
        self.repo._store["c1"] = chapter
        self.repo.set_document("c1", "d1")
        self.repo._pov_matches[("kiral",)] = {"id": "k1", "title": "Karakas"}
        doc_repo = StubDocumentRepo()
        doc_repo._store["d1"] = Document(id="d1", title="T", author="A", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("T", "", "Opening 1", "---\nid: c1\ntitle: Opening 1\n---\n\nbody\n")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        result = svc.set_pov("c1", "Kiral", owner=self._OWNER)

        assert result == {"applied": True, "pov": {"id": "k1", "title": "Karakas"}, "warning": None}
        assert chapter.pov == "k1"
        content = store.read_chapter("T", "", "Opening 1")
        assert content is not None and "pov: Karakas" in content

    def test_set_pov_normalizes_a_hyphenated_character_name(self, tmp_path) -> None:
        chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
        self.repo._store["c1"] = chapter
        self.repo.set_document("c1", "d1")
        self.repo._pov_matches[("jer", "bear")] = {"id": "k1", "title": "Jer-bear"}
        doc_repo = StubDocumentRepo()
        doc_repo._store["d1"] = Document(id="d1", title="T", author="A", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("T", "", "Opening 1", "---\nid: c1\ntitle: Opening 1\n---\n\nbody\n")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        result = svc.set_pov("c1", "Jer-bear", owner=self._OWNER)

        assert result == {"applied": True, "pov": {"id": "k1", "title": "Jer-bear"}, "warning": None}
        assert chapter.pov == "k1"

    def test_set_pov_suggests_instead_of_applying_when_only_a_substring_matches(self) -> None:
        chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
        self.repo._store["c1"] = chapter
        self.repo.set_document("c1", "d1")
        self.repo._pov_suggestions["kira"] = [{"id": "k1", "title": "Karakas"}]

        result = self.svc.set_pov("c1", "Kira", owner=self._OWNER)

        assert result == {
            "applied": False,
            "pov": None,
            "warning": 'The pov "Kira" did not match any character chapter; perhaps you meant "Karakas"',
            "suggestion": "Karakas",
        }
        assert chapter.pov == ""
        assert not self.uow.registered

    def test_set_pov_warns_when_nothing_matches(self) -> None:
        chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
        self.repo._store["c1"] = chapter
        self.repo.set_document("c1", "d1")

        result = self.svc.set_pov("c1", "Zzz", owner=self._OWNER)

        assert result == {
            "applied": False,
            "pov": None,
            "warning": 'The pov "Zzz" did not match any character chapter',
            "suggestion": None,
        }
        assert chapter.pov == ""

    def test_set_pov_of_an_unknown_chapter_is_none(self) -> None:
        assert self.svc.set_pov("nope", "Karakas", owner=self._OWNER) is None

    def test_renumber_unknown_document_is_none(self) -> None:
        assert self.svc.renumber("nope", owner=self._OWNER) is None

    def test_renumber_document_without_chapters_is_empty(self) -> None:
        self._own_document()

        assert self.svc.renumber("d1", owner=self._OWNER) == []

    def test_renumber_renames_files_through_the_store(self, tmp_path) -> None:
        ch1 = Chapter(id="c1", title="Prologue 0", act="Act I", state=DataState.SYNC)
        ch2 = Chapter(id="c2", title="Setup 5b", act="Act I", state=DataState.SYNC)
        self.repo._store["c1"] = ch1
        self.repo._store["c2"] = ch2
        self.repo.set_index("c1", 0)
        self.repo.set_index("c2", 1)
        doc_repo = StubDocumentRepo()
        doc_repo._store["d1"] = Document(id="d1", title="T", author="A", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("T", "Act I", "Prologue 0", "---\ntitle: Prologue 0\n---\n\n# body\n")
        store.write_chapter("T", "Act I", "Setup 5b", "---\ntitle: Setup 5b\n---\n\n# body\n")
        store.git_commit("T", "materialize: doc")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        result = svc.renumber("d1", owner=self._OWNER)

        assert result == [
            {"id": "c1", "old_title": "Prologue 0", "new_title": "Prologue 1"},
            {"id": "c2", "old_title": "Setup 5b", "new_title": "Setup 2"},
        ]
        assert not store.chapter_exists("T", "Act I", "Prologue 0")
        assert not store.chapter_exists("T", "Act I", "Setup 5b")
        first = store.read_chapter("T", "Act I", "Prologue 1")
        second = store.read_chapter("T", "Act I", "Setup 2")
        assert first is not None and "title: Prologue 1" in first
        assert second is not None and "title: Setup 2" in second

    def test_update_returns_none_when_missing(self) -> None:
        assert self.svc.update("nonexistent", "T", owner=self._OWNER) is None

    def test_delete_returns_false_when_missing(self) -> None:
        assert self.svc.delete("nonexistent", owner=self._OWNER) is False

    def test_delete_sets_state(self) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        assert self.svc.delete("c1", owner=self._OWNER) is True
        assert ch.state == DataState.DELETED

    def test_delete_forgets_the_chapters_pov_analyses(self) -> None:
        store = StubPovAnalyses()
        svc = ChapterService(uow_factory=self.factory, chapter_repo=self.repo, pov_analyses=store)
        self.repo._store["c1"] = Chapter(id="c1", title="Ch1", state=DataState.SYNC)

        assert svc.delete("missing", owner=self._OWNER) is False
        assert svc.delete("c1", owner=self._OWNER) is True

        assert store.deleted == ["c1"]

    def test_delete_survives_analyses_that_cannot_be_removed(self) -> None:
        svc = ChapterService(uow_factory=self.factory, chapter_repo=self.repo, pov_analyses=StubPovAnalyses(broken=True))
        self.repo._store["c1"] = Chapter(id="c1", title="Ch1", state=DataState.SYNC)

        assert svc.delete("c1", owner=self._OWNER) is True

    def test_delete_removes_store_file_when_document_resolved(self, tmp_path) -> None:

        def git_status() -> str:
            return subprocess.run(
                ["git", "status", "--porcelain"], cwd=str(store.account_dir()), capture_output=True, text=True, check=False
            ).stdout.strip()

        ch = Chapter(id="c1", title="Ch1", act="Act I", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo = StubDocumentRepo()
        doc_repo._store["d1"] = Document(id="d1", title="T", author="A", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("T", "Act I", "Ch1", "# body\n")
        store.git_commit("T", "materialize: doc")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )
        svc.delete("c1", owner=self._OWNER)
        assert not store.chapter_exists("T", "Act I", "Ch1")
        assert ch.state == DataState.DELETED
        assert self.uow.committed
        assert git_status() == ""

    def test_delete_without_store_still_marks_deleted(self) -> None:
        self.repo.set_document("c1", "d1")
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.svc.delete("c1", owner=self._OWNER)
        assert ch.state == DataState.DELETED

    def _git_store(self, tmp_path) -> DocumentStore:
        return DocumentStore(base_dir=tmp_path, account_id=self._OWNER)

    def test_open_uses_shell_load(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc_repo.forbid_full_load = True
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("Faith", "", "Intro", "hand edit\n")
        svc = self._service_with_store(tmp_path, nlp=nlp)

        assert svc.open("c1", owner=self._OWNER) is ch

    def test_open_document_uses_shell_load(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        doc_repo.forbid_full_load = True
        store = self._git_store(tmp_path)
        store.write_chapter("Faith", "", "Intro", '---\nid: c1\ntitle: Intro\n---\n\n<span data-par-id="p1">\nEdited.\n</span>\n')
        svc = self._service_with_store(tmp_path, nlp=nlp, doc_repo=doc_repo)

        content = svc.open_document("c1", owner=self._OWNER)

        assert content is not None
        assert "Edited." in content

    def test_open_document_readonly_returns_the_file_as_is(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        store = self._git_store(tmp_path)
        raw = "# Intro\n\nA hand-edited body, not canonical.\n"
        store.write_chapter("Faith", "", "Intro", raw)
        svc = self._service_with_store(tmp_path, nlp=nlp, doc_repo=doc_repo)

        content = svc.open_document("c1", owner=self._OWNER, readonly=True)

        assert content == raw  # byte-for-byte, not reconciled
        assert not self.uow.committed  # no apply_chapter_file ran

    def test_open_document_readonly_materialises_a_missing_file(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.models.token import Token

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        paragraph = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(state=DataState.SYNC)
        sentence.tokens.append(Token(text="Body.", trailing_ws=" ", state=DataState.SYNC))
        paragraph.sentences.append(sentence)
        ch.paragraphs.append(paragraph)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        svc = self._service_with_store(tmp_path, nlp=nlp, doc_repo=doc_repo)

        content = svc.open_document("c1", owner=self._OWNER, readonly=True)

        assert content is not None
        assert "Body." in content

    def test_save_document_uses_shell_load(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        doc_repo.forbid_full_load = True
        store = self._git_store(tmp_path)
        store.write_chapter("Faith", "", "Intro", '---\nid: c1\ntitle: Intro\n---\n\n<span data-par-id="p1">\nEdited.\n</span>\n')
        svc = self._service_with_store(tmp_path, nlp=nlp, doc_repo=doc_repo)

        result = svc.save_document("c1", '<span data-par-id="p1">\nSaved.\n</span>', owner=self._OWNER)

        assert result is not None
        assert "Saved." in result.content

    def test_create_uses_shell_load(self, tmp_path, nlp, doc_repo) -> None:
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc_repo.forbid_full_load = True
        store = self._git_store(tmp_path)
        svc = self._service_with_store(tmp_path, nlp=nlp, doc_repo=doc_repo)

        svc.create("c1", title="Intro", document_id="d1", owner=self._OWNER)

        assert store.read_chapter("Faith", "", "Intro") is not None

    def test_update_uses_shell_load(self, tmp_path, doc_repo) -> None:
        ch = Chapter(id="c1", title="Old", act="Act I", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo._store["d1"] = Document(id="d1", title="T", author="A", owner=self._OWNER, state=DataState.SYNC)
        doc_repo.forbid_full_load = True
        store = self._git_store(tmp_path)
        store.write_chapter("T", "Act I", "Old", "---\ntitle: Old\n---\n\n# body\n")
        store.git_commit("T", "materialize: doc")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        result = svc.update("c1", title="New", owner=self._OWNER)

        assert result is ch
        assert ch.title == "New"

    def test_delete_uses_shell_load(self, tmp_path, doc_repo) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo._store["d1"] = Document(id="d1", title="T", author="A", owner=self._OWNER, state=DataState.SYNC)
        doc_repo.forbid_full_load = True
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

        svc.delete("c1", owner=self._OWNER)

    def test_move_returns_none_when_missing(self) -> None:
        assert self.svc.move("nonexistent", after_chapter_id=None, owner=self._OWNER) is None

    def test_move_returns_none_when_orphaned(self) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        assert self.svc.move("c1", after_chapter_id=None, owner=self._OWNER) is None

    def test_move_after_itself_is_noop(self) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        result = self.svc.move("c1", after_chapter_id="c1", owner=self._OWNER)
        assert result is ch
        assert not self.repo._reorders

    def test_move_first_orders_chapter_at_head(self) -> None:
        c1 = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        c2 = Chapter(id="c2", title="Ch2", state=DataState.SYNC)
        for ch in (c1, c2):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, list((c1, c2)).index(ch))

        self.svc.move("c2", after_chapter_id=None, owner=self._OWNER)

        assert self.repo._reorders == [("d1", ["c2", "c1"])]

    def test_move_after_chapter_uses_new_order(self) -> None:
        c1 = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        c2 = Chapter(id="c2", title="Ch2", state=DataState.SYNC)
        c3 = Chapter(id="c3", title="Ch3", state=DataState.SYNC)
        for ch in (c1, c2, c3):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, list((c1, c2, c3)).index(ch))

        self.svc.move("c3", after_chapter_id="c1", owner=self._OWNER)

        assert self.repo._reorders == [("d1", ["c1", "c3", "c2"])]

    def test_move_after_unknown_chapter_raises(self) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        with pytest.raises(ChapterAfterNotFoundError):
            self.svc.move("c1", after_chapter_id="ghost", owner=self._OWNER)
        assert not self.repo._reorders

    def test_move_after_chapter_adopts_predecessor_act(self) -> None:
        c1 = Chapter(id="c1", title="Ch1", act="Act I", state=DataState.SYNC)
        c2 = Chapter(id="c2", title="Ch2", act="Act II", state=DataState.SYNC)
        c3 = Chapter(id="c3", title="Ch3", act="Act III", state=DataState.SYNC)
        for ch in (c1, c2, c3):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, list((c1, c2, c3)).index(ch))

        self.svc.move("c3", after_chapter_id="c1", owner=self._OWNER)

        assert c3.act == "Act I"
        assert c3.state == DataState.CHANGED
        assert c1.act == "Act I"
        assert c2.act == "Act II"
        assert self.uow.registered and self.uow.registered[0][0] is c3
        assert self.uow.committed
        assert self.repo._reorders == [("d1", ["c1", "c3", "c2"])]

    def test_move_first_adopts_old_first_chapter_act(self) -> None:
        c1 = Chapter(id="c1", title="Ch1", act="Act I", state=DataState.SYNC)
        c2 = Chapter(id="c2", title="Ch2", act="Act II", state=DataState.SYNC)
        for ch in (c1, c2):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, list((c1, c2)).index(ch))

        self.svc.move("c2", after_chapter_id=None, owner=self._OWNER)

        assert c2.act == "Act I"
        assert c1.act == "Act I"
        assert self.uow.committed
        assert self.repo._reorders == [("d1", ["c2", "c1"])]

    def test_move_overwrites_act_even_to_empty(self) -> None:
        c1 = Chapter(id="c1", title="Ch1", act="", state=DataState.SYNC)
        c2 = Chapter(id="c2", title="Ch2", act="Act II", state=DataState.SYNC)
        for ch in (c1, c2):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
        self.repo.set_index("c1", 1)
        self.repo.set_index("c2", 0)

        self.svc.move("c2", after_chapter_id="c1", owner=self._OWNER)

        assert c2.act == ""
        assert self.uow.committed
        assert self.repo._reorders == [("d1", ["c1", "c2"])]

    def test_move_does_not_register_act_when_order_unchanged(self) -> None:
        c1 = Chapter(id="c1", title="Ch1", act="Act I", state=DataState.SYNC)
        c2 = Chapter(id="c2", title="Ch2", act="", state=DataState.SYNC)
        for ch in (c1, c2):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, list((c1, c2)).index(ch))

        self.svc.move("c1", after_chapter_id=None, owner=self._OWNER)

        assert c1.act == "Act I"
        assert c2.act == ""
        assert not self.uow.registered
        assert not self.uow.committed
        assert self.repo._reorders == [("d1", ["c1", "c2"])]

    def test_move_after_the_chapter_it_already_follows_takes_that_chapters_act(self) -> None:
        last_of_act_one = Chapter(id="c19", title="Ch19", act="Act I", state=DataState.SYNC)
        first_of_act_two = Chapter(id="c20", title="Ch20", act="Act II", state=DataState.SYNC)
        for index, ch in enumerate((last_of_act_one, first_of_act_two)):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, index)

        self.svc.move("c20", after_chapter_id="c19", owner=self._OWNER)

        assert first_of_act_two.act == "Act I"
        assert self.uow.committed

    def test_move_rejects_landing_in_other_category(self) -> None:
        chapter = Chapter(id="c1", title="Ch1", act="Act I", category="Chapter", state=DataState.SYNC)
        character = Chapter(id="char", title="Dramatis", category="Character", state=DataState.SYNC)
        for ch, index in ((chapter, 0), (character, 1)):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, index)

        with pytest.raises(ChapterCategoryMismatchError):
            self.svc.move("char", after_chapter_id="c1", owner=self._OWNER)

        assert not self.repo._reorders
        assert character.act == ""
        assert character.category == "Character"

    def test_move_first_rejects_other_category(self) -> None:
        chapter = Chapter(id="c1", title="Ch1", act="Act I", category="Chapter", state=DataState.SYNC)
        character = Chapter(id="char", title="Dramatis", category="Character", state=DataState.SYNC)
        for ch, index in ((chapter, 0), (character, 1)):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, index)

        with pytest.raises(ChapterCategoryMismatchError):
            self.svc.move("char", after_chapter_id=None, owner=self._OWNER)

        assert not self.repo._reorders

    def test_move_within_category_still_reorders(self) -> None:
        first = Chapter(id="a", title="A", category="Character", state=DataState.SYNC)
        second = Chapter(id="b", title="B", category="Character", state=DataState.SYNC)
        for ch, index in ((first, 0), (second, 1)):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, index)

        self.svc.move("b", after_chapter_id=None, owner=self._OWNER)

        assert self.repo._reorders == [("d1", ["b", "a"])]

    def test_move_to_front_of_own_block_keeps_act(self) -> None:
        chapter = Chapter(id="c1", title="Ch1", act="Act I", category="Chapter", state=DataState.SYNC)
        first = Chapter(id="a", title="A", category="Character", state=DataState.SYNC)
        second = Chapter(id="b", title="B", category="Character", state=DataState.SYNC)
        for ch, index in ((chapter, 0), (first, 1), (second, 2)):
            self.repo._store[ch.id] = ch
            self.repo.set_document(ch.id, "d1")
            self.repo.set_index(ch.id, index)

        self.svc.move("b", after_chapter_id="c1", owner=self._OWNER)

        assert self.repo._reorders == [("d1", ["c1", "b", "a"])]
        assert second.act == ""
        assert second.category == "Character"
        assert not self.uow.committed

    def test_open_returns_none_when_missing(self) -> None:
        assert self.svc.open("nonexistent", owner=self._OWNER) is None

    def test_open_without_store_returns_chapter(self) -> None:
        ch = Chapter(id="c1", title="Ch1", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        assert self.svc.open("c1", owner=self._OWNER) is ch

    def test_open_materializes_missing_chapter_file(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        opened = svc.open("c1", owner=self._OWNER)

        assert opened is ch
        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert content.startswith("---")
        assert "Intro" in content
        result = subprocess.run(
            ["git", "log", "--format=%H"],
            cwd=str(store.account_dir()),
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0
        assert result.stdout.strip()

    def test_open_materializes_character_chapter_under_characters_dir(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Dramatis", category="Character", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        opened = svc.open("c1", owner=self._OWNER)

        assert opened is ch
        content = store.read_chapter("Faith", "", "Dramatis", category="Character")
        assert content is not None

    def test_open_does_not_overwrite_existing_chapter_file(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("Faith", "", "Intro", "hand edit\n")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        opened = svc.open("c1", owner=self._OWNER)

        assert opened is ch
        assert store.read_chapter("Faith", "", "Intro") == "hand edit\n"

    def test_open_without_document_skips_materialization(self, tmp_path, nlp) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        opened = svc.open("c1", owner=self._OWNER)

        assert opened is ch
        assert store.read_chapter("Faith", "", "Intro") is None

    def test_save_lock_shared_per_chapter(self) -> None:
        assert self.svc._save_lock("c1") is self.svc._save_lock("c1")
        assert self.svc._save_lock("c1") is not self.svc._save_lock("c2")

    def test_save_lock_evicts_when_idle(self) -> None:
        first = self.svc._save_lock("c1")
        self.svc._save_release("c1")
        assert "c1" not in self.svc._save_locks
        second = self.svc._save_lock("c1")
        assert second is not first
        self.svc._save_release("c1")

    def test_save_document_returns_none_when_missing(self) -> None:
        assert self.svc.save_document("nonexistent", "Hello", owner=self._OWNER) is None

    def test_save_document_returns_none_without_store(self, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        svc = ChapterService(uow_factory=self.factory, chapter_repo=self.repo, document_repo=doc_repo)
        assert svc.save_document("c1", "Hello", owner=self._OWNER) is None

    def test_save_document_returns_none_for_orphan(self, tmp_path, nlp) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=StubDocumentRepo(),
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )
        assert svc.save_document("c1", "Hello", owner=self._OWNER) is None

    def test_save_document_writes_force_identity_applies_and_snaps(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        result = svc.save_document("c1", "Hello there.\n\nSecond paragraph.", owner=self._OWNER)

        assert result is not None
        assert result.summary.created is False
        assert result.summary.added == 2
        assert "Hello there." in result.content
        assert "data-par-id" in result.content
        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert "id: c1" in content
        assert "title: Intro" in content
        log = subprocess.run(
            ["git", "log", "--format=%H"],
            cwd=str(store.account_dir()),
            capture_output=True,
            text=True,
            check=False,
        )
        assert log.returncode == 0
        assert log.stdout.strip()

    def test_a_resave_writes_the_name_spans_of_unchanged_paragraphs(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        mentions_repo = MagicMock()
        mentions_repo.document_mentions.return_value = {}
        mentions_repo.token_names.return_value = {}
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
            mentions_repo=mentions_repo,
            mentions_chapter_repo=MagicMock(),
            mentions_sentence_repo=MagicMock(),
            mentions_scheduler=MagicMock(),
        )
        first = svc.save_document("c1", "Hello there.", owner=self._OWNER)
        assert first is not None
        hello_token = self.repo._store["c1"].paragraphs[0].sentences[0].tokens[0]
        mentions_repo.token_names.return_value = {hello_token.id: "Jael"}

        again = svc.save_document("c1", first.content + "\n\nA new paragraph.", owner=self._OWNER)

        assert again is not None
        assert f'<span character="Jael">{hello_token.text}</span>' in again.content

    def test_a_saves_reply_carries_the_speaker_spans_of_changed_and_unchanged_quotes(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        mentions_repo = MagicMock()
        mentions_repo.document_mentions.return_value = {}
        mentions_repo.token_names.return_value = {}
        characters = MagicMock()
        characters.list_characters.return_value = [Chapter(id="k1", title="Mary", category="Character", first_name="Mary")]
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
            mentions_repo=mentions_repo,
            mentions_chapter_repo=characters,
            mentions_sentence_repo=MagicMock(),
            mentions_scheduler=MagicMock(),
        )

        def without_spans(content: str) -> str:
            return re.sub(r'<span speaker="[^"]*" utterance="[^"]*">(.*?)</span>', r"\1", content)

        first = svc.save_document("c1", '"Come here."', owner=self._OWNER)
        assert first is not None
        paragraph_id = self.repo._store["c1"].paragraphs[0].id
        span = f'<span speaker="" utterance="{paragraph_id}:'
        assert span in first.content

        unchanged = svc.save_document("c1", without_spans(first.content), owner=self._OWNER)
        assert unchanged is not None
        assert unchanged.content == first.content

        corrected = without_spans(first.content).replace(f'"{paragraph_id}"', f'"{paragraph_id}" data-speakers="1:Mary@0000"')
        changed = svc.save_document("c1", corrected, owner=self._OWNER)
        assert changed is not None
        assert f'<span speaker="Mary" utterance="{paragraph_id}:' in changed.content

    @pytest.mark.parametrize(
        ("category", "saved_text"),
        [("Chapter", "He waited … then left."), ("Character", "He waited... then left.")],
    )
    def test_a_save_tidies_the_ellipses_of_a_manuscript_chapter_only(self, tmp_path, nlp, doc_repo, category, saved_text) -> None:
        ch = Chapter(id="c1", title="Intro", category=category, state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        result = svc.save_document("c1", "He waited... then left.", owner=self._OWNER)

        assert result is not None
        assert saved_text in result.content.replace("\n", " ")
        assert self.repo._store["c1"].paragraphs[0].get_text().strip() == saved_text
        again = svc.save_document("c1", result.content, owner=self._OWNER)
        assert again is not None
        assert again.summary.changed == 0

    def test_refresh_mentions_markup_writes_the_speaker_spans(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        mentions_repo = MagicMock()
        mentions_repo.document_mentions.return_value = {}
        mentions_repo.token_names.return_value = {}
        sentence_repo = MagicMock()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
            mentions_repo=mentions_repo,
            mentions_chapter_repo=MagicMock(),
            mentions_sentence_repo=sentence_repo,
            mentions_scheduler=MagicMock(),
        )
        assert svc.save_document("c1", "Hello there.", owner=self._OWNER) is not None
        hello_token = self.repo._store["c1"].paragraphs[0].sentences[0].tokens[0]
        mary = SpeakerEdge(character_id="k1", title="Mary", method="name", confidence=1.0)
        sentence_repo.list_utterances.return_value = [
            UtteranceRecord(id="u-1", paragraph_id="p", ordinal=1, text="Hello", text_hash="abcd", edges=(mary,))
        ]
        sentence_repo.utterance_tokens.return_value = {"u-1": [hello_token.id]}

        svc._refresh_mentions_markup("c1", owner=self._OWNER)

        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert f'<span speaker="Mary" utterance="u-1">{hello_token.text}</span>' in content

    def test_refresh_mentions_markup_writes_and_commits_data_mentions(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        mentions_repo = MagicMock()
        mentions_repo.document_mentions.return_value = {}
        mentions_chapter_repo = MagicMock()
        mentions_chapter_repo.list_characters.return_value = [Chapter(id="k1", title="Jael", category="Character")]
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
            mentions_repo=mentions_repo,
            mentions_chapter_repo=mentions_chapter_repo,
            mentions_sentence_repo=MagicMock(),
            mentions_scheduler=MagicMock(),
        )
        saved = svc.save_document("c1", "Hello there.", owner=self._OWNER)
        assert saved is not None
        paragraph_id = saved.content.split('data-par-id="')[1].split('"')[0]
        mentions_repo.document_mentions.return_value = {paragraph_id: ["k1"]}
        hello_token = self.repo._store["c1"].paragraphs[0].sentences[0].tokens[0]
        mentions_repo.token_names.return_value = {hello_token.id: "Jael"}

        svc._refresh_mentions_markup("c1", owner=self._OWNER)

        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert 'data-mentions="Jael"' in content
        assert f'<span character="Jael">{hello_token.text}</span>' in content
        mentions_repo.token_names.assert_called_with(self._OWNER, chapter_id="c1")
        log = subprocess.run(
            ["git", "log", "--format=%s"],
            cwd=str(store.account_dir()),
            capture_output=True,
            text=True,
            check=False,
        )
        assert log.returncode == 0
        assert f"mentions: chapter {ch.id[:8]}" in log.stdout

    def test_trigger_mentions_passes_a_markup_refresh_callback(self, monkeypatch) -> None:
        ch = Chapter(id="c1", title="Intro", category="Chapter", state=DataState.SYNC)
        scheduler = MagicMock()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            mentions_repo=MagicMock(),
            mentions_scheduler=scheduler,
        )
        refresh = MagicMock()
        monkeypatch.setattr(svc, "_refresh_mentions_markup", refresh)

        svc._trigger_mentions(ch, "d1", ("", "", (), ()), self._OWNER)

        factory = scheduler.schedule.call_args.args[1]
        factory.keywords["refresh_markup"]("c1")

        refresh.assert_called_once_with("c1", owner=self._OWNER)

    def test_scheduled_attribution_passes_a_markup_refresh_callback(self, monkeypatch) -> None:
        ch = Chapter(id="c1", title="Intro", category="Chapter", state=DataState.SYNC)
        scheduler = MagicMock()
        evaluate = MagicMock()
        monkeypatch.setattr("dockb.services.crud_services.evaluate_chapter_structured_attribution", evaluate)
        document_repo = MagicMock()
        document_repo.load_attrs.return_value = {"nightly_attribution": True}
        self.repo.set_document("c1", "d1")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=document_repo,
            mentions_repo=MagicMock(),
            mentions_scheduler=MagicMock(),
            mentions_sentence_repo=MagicMock(),
            attribution_scheduler=scheduler,
        )
        refresh = MagicMock()
        monkeypatch.setattr(svc, "_refresh_mentions_markup", refresh)

        svc._trigger_mentions(ch, "d1", ("", "", (), ()), self._OWNER)
        job = scheduler.schedule.call_args.args[1]
        job()
        evaluate.call_args.kwargs["refresh_markup"]("c1")

        refresh.assert_called_once_with("c1", owner=self._OWNER)

    def test_save_document_forces_act_into_front_matter(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", act="Act I", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        svc.save_document("c1", "Body text.", owner=self._OWNER)

        content = read_file(store.chapter_file("Faith", "Act I", "Intro"))
        assert "act: Act I" in content

    def test_save_document_does_not_force_empty_act(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        svc.save_document("c1", "Body text.", owner=self._OWNER)

        content = read_file(store.chapter_file("Faith", "", "Intro"))
        assert "act" not in content

    def test_save_document_overwrites_conflicting_identity(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        result = svc.save_document(
            "c1",
            "---\nid: other-one\ntitle: Wrong\n---\nConflicting identity here.",
            owner=self._OWNER,
        )

        assert result is not None
        content = store.read_chapter("Faith", "", "Intro")
        assert content is not None
        assert "id: c1" in content
        assert "title: Intro" in content
        assert "id: other-one" not in content

    def test_save_document_absorbs_changed_paragraph(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.models.token import Token

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Old text here.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        ch.paragraphs.append(para)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        result = svc.save_document("c1", '<span data-par-id="p1">\nNew text here.\n</span>', owner=self._OWNER)

        assert result is not None
        assert result.summary.changed == 1
        assert "New text here." in result.content

    def test_save_document_records_stage_timings(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.timing import trace

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        para.sentences.append(sentence)
        ch.paragraphs.append(para)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        with trace() as timings:
            result = svc.save_document("c1", '<span data-par-id="p1">\nNew text here.\n</span>', owner=self._OWNER)

        assert result is not None
        names = [part.split(" ")[0] for part in timings.summary().split(", ")]
        assert names == [
            "repo.chapter.load",
            "repo.chapter.find_document_id",
            "repo.document.load",
            "stage.write_chapter",
            "stage.apply_chapter_file",
            "stage.parse_file",
            "stage.spacy",
            "stage.persist",
            "stage.render",
            "stage.git_commit",
            "stage.trigger_mentions",
            "stage.read_chapter",
        ]

    def test_trigger_mentions_schedules_the_job_on_the_mentions_repositories(self) -> None:
        scheduler = _RecordingScheduler()
        mentions_repo = object()
        mentions_chapter_repo = object()
        mentions_sentence_repo = object()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            mentions_repo=mentions_repo,
            mentions_chapter_repo=mentions_chapter_repo,
            mentions_sentence_repo=mentions_sentence_repo,
            mentions_scheduler=scheduler,
        )
        ch = Chapter(id="c1", title="Intro", category="Chapter", state=DataState.SYNC)

        svc._trigger_mentions(ch, "d1", (None, None, (), ()), self._OWNER)

        assert len(scheduler.jobs) == 1
        chapter_id, make_job = scheduler.jobs[0]
        assert chapter_id == "c1"
        job = make_job()
        assert job._repos[0] is mentions_repo
        assert job._repos[1] is mentions_chapter_repo
        assert job._sentence_repo is mentions_sentence_repo

    def test_trigger_mentions_schedules_a_document_wide_job_for_an_identity_change(self) -> None:
        scheduler = _RecordingScheduler()
        mentions_repo = object()
        mentions_sentence_repo = object()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            mentions_repo=mentions_repo,
            mentions_sentence_repo=mentions_sentence_repo,
            mentions_scheduler=scheduler,
        )

        ch = Chapter(id="k1", title="Karakas", category="Character", state=DataState.SYNC)
        ch.first_name = "Kiral"
        ch.surname = "Karakas"

        svc._trigger_mentions(ch, "d1", (None, None, (), ()), self._OWNER)

        assert len(scheduler.jobs) == 1
        chapter_id, make_job = scheduler.jobs[0]
        assert chapter_id == "k1"  # keyed by the character that triggered it
        job = make_job()
        assert job.document_id == "d1"
        assert job._repos[0] is mentions_repo
        assert job._sentence_repo is mentions_sentence_repo

    @pytest.mark.parametrize(
        ("category", "before_identity"),
        [("Chapter", (None, None, (), ())), ("Character", ("", "", (), ()))],
    )
    def test_trigger_mentions_gives_the_job_the_services_spacy_model(self, category, before_identity) -> None:
        scheduler = _RecordingScheduler()
        nlp = object()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            nlp=nlp,
            mentions_repo=object(),
            mentions_sentence_repo=object(),
            mentions_scheduler=scheduler,
        )
        ch = Chapter(id="c1", title="Kiral", category=category, state=DataState.SYNC)
        ch.first_name = "Kiral"

        svc._trigger_mentions(ch, "d1", before_identity, self._OWNER)

        _chapter_id, make_job = scheduler.jobs[0]
        assert make_job()._nlp is nlp

    def _character_service(self, tmp_path, nlp, doc_repo, scheduler, category="Character") -> ChapterService:
        ch = Chapter(id="k1", title="Jael", category=category, state=DataState.SYNC)
        if category == "Character":
            ch.first_name = "Jael"
            ch.surname = "Adams"
            ch.middle_names = ["Ruth"]
            ch.nicknames = ["Jay"]
            ch.age = 29
            ch.location = "Brisbane"
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["k1"] = ch
        self.repo.set_document("k1", "d1")
        return ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
            mentions_repo=MagicMock(),
            mentions_chapter_repo=MagicMock(),
            mentions_scheduler=scheduler,
            attribution_scheduler=MagicMock(),
        )

    def test_character_attributes_reads_the_stored_details(self, tmp_path, nlp, doc_repo) -> None:
        svc = self._character_service(tmp_path, nlp, doc_repo, _RecordingScheduler())

        assert svc.character_attributes("k1", owner=self._OWNER) == CharacterAttributes(
            first_name="Jael", middle_names=["Ruth"], surname="Adams", nicknames=["Jay"], age=29, location="Brisbane", gender=None
        )

    def test_save_character_attributes_replaces_graph_and_file_and_keeps_the_text(self, tmp_path, nlp, doc_repo) -> None:
        svc = self._character_service(tmp_path, nlp, doc_repo, _RecordingScheduler())
        svc.save_document(
            "k1",
            "---\nfirst_name: Jael\nsurname: Adams\nage: 29\nlocation: Brisbane\nnote: keep me\n---\n\nRole in Story: lead.",
            owner=self._OWNER,
        )
        wanted = CharacterAttributes(first_name="Jael", surname="O'Neil: elder", nicknames=["Dell’unto", "Vox"], gender="female")

        result = svc.save_character_attributes("k1", wanted, owner=self._OWNER)

        assert result is not None
        assert svc.character_attributes("k1", owner=self._OWNER) == wanted
        attrs, body = front_matter.parse(result.content)
        assert attrs == {
            "note": "keep me",
            "id": "k1",
            "title": "Jael",
            "category": "Character",
            "first_name": "Jael",
            "surname": "O'Neil: elder",
            "nicknames": ["Dell’unto", "Vox"],
            "gender": "female",
        }
        assert "Role in Story: lead." in body
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        assert store.read_chapter("Faith", "", "Jael", "Character") == result.content

    def test_save_character_attributes_refuses_anything_but_an_owned_character(self, tmp_path, nlp, doc_repo) -> None:
        svc = self._character_service(tmp_path, nlp, doc_repo, _RecordingScheduler(), category="Chapter")

        assert svc.character_attributes("k1", owner=self._OWNER) is None
        assert svc.save_character_attributes("k1", CharacterAttributes(), owner=self._OWNER) is None
        assert svc.character_attributes("ghost", owner=self._OWNER) is None
        assert svc.save_character_attributes("ghost", CharacterAttributes(), owner=self._OWNER) is None

    @pytest.mark.parametrize(
        ("changes", "evaluations"),
        [({"gender": "female"}, 1), ({"surname": "Smith"}, 1), ({"age": 30, "location": "Perth"}, 0)],
    )
    def test_a_changed_name_or_gender_evaluates_the_documents_mentions(self, tmp_path, nlp, doc_repo, changes, evaluations) -> None:
        scheduler = _RecordingScheduler()
        svc = self._character_service(tmp_path, nlp, doc_repo, scheduler)
        stored = svc.character_attributes("k1", owner=self._OWNER)
        assert stored is not None

        svc.save_character_attributes("k1", replace(stored, **changes), owner=self._OWNER)

        assert len(scheduler.jobs) == evaluations

    def test_save_document_loads_the_chapter_once(self, tmp_path, nlp, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        repo = _CountingChapterRepo()
        repo._store["c1"] = ch
        repo.set_document("c1", "d1")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        result = svc.save_document("c1", "Hello there.\n\nSecond paragraph.", owner=self._OWNER)

        assert result is not None
        assert result.summary.added == 2
        assert repo.load_calls == ["c1"]  # the hand-off to apply_chapter_file is not a second read

    def test_open_document_returns_none_when_missing(self) -> None:
        assert self.svc.open_document("nonexistent", owner=self._OWNER) is None

    def test_open_document_returns_none_without_store(self, doc_repo) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        svc = ChapterService(uow_factory=self.factory, chapter_repo=self.repo, document_repo=doc_repo)
        assert svc.open_document("c1", owner=self._OWNER) is None

    def test_open_document_returns_none_for_orphan(self, tmp_path, nlp) -> None:
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=StubDocumentRepo(),
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )
        assert svc.open_document("c1", owner=self._OWNER) is None

    def test_open_document_materializes_missing_file(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.models.token import Token

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Hello world.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        ch.paragraphs.append(para)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        content = svc.open_document("c1", owner=self._OWNER)

        assert content is not None
        assert "Hello world." in content
        assert content.startswith("---")
        log = subprocess.run(
            ["git", "log", "--format=%H"],
            cwd=str(store.account_dir()),
            capture_output=True,
            text=True,
            check=False,
        )
        assert log.returncode == 0
        assert log.stdout.strip()

    def test_open_document_absorbs_hand_edit(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.models.token import Token

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Old text.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        ch.paragraphs.append(para)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("Faith", "", "Intro", '---\nid: c1\ntitle: Intro\n---\n<span data-par-id="p1">\nEdited text.\n</span>\n')
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        content = svc.open_document("c1", owner=self._OWNER)

        assert content is not None
        assert "Edited text." in content
        log = subprocess.run(
            ["git", "log", "--format=%H"],
            cwd=str(store.account_dir()),
            capture_output=True,
            text=True,
            check=False,
        )
        assert log.returncode == 0
        assert log.stdout.strip()

    def test_open_document_records_stage_timings(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.models.token import Token
        from dockb.timing import trace

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Old text.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        ch.paragraphs.append(para)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("Faith", "", "Intro", '---\nid: c1\ntitle: Intro\n---\n<span data-par-id="p1">\nEdited text.\n</span>\n')
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        with trace() as timings:
            content = svc.open_document("c1", owner=self._OWNER)

        assert content is not None
        names = [part.split(" ")[0] for part in timings.summary().split(", ")]
        assert names == [
            "repo.chapter.load",
            "repo.chapter.find_document_id",
            "repo.document.load",
            "stage.apply_chapter_file",
            "stage.parse_file",
            "stage.spacy",
            "stage.persist",
            "stage.render",
            "stage.git_commit",
            "stage.read_chapter",
        ]

    def test_open_document_loads_the_chapter_once(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.models.token import Token

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        para = Paragraph(id="p1", state=DataState.SYNC)
        sentence = Sentence(id="s1", state=DataState.SYNC)
        token = Token()
        token.set_text("Old text.")
        sentence.tokens.append(token)
        para.sentences.append(sentence)
        ch.paragraphs.append(para)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        repo = _CountingChapterRepo()
        repo._store["c1"] = ch
        repo.set_document("c1", "d1")
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("Faith", "", "Intro", '---\nid: c1\ntitle: Intro\n---\n<span data-par-id="p1">\nEdited text.\n</span>\n')
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        content = svc.open_document("c1", owner=self._OWNER)

        assert content is not None
        assert "Edited text." in content
        assert repo.load_calls == ["c1"]  # reconciling the hand edit reuses the chapter already in hand

    def test_open_document_records_materialize_stage(self, tmp_path, nlp, doc_repo) -> None:
        from dockb.timing import trace

        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        doc.chapters.append(ch)
        doc_repo._store["d1"] = doc
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
        )

        with trace() as timings:
            content = svc.open_document("c1", owner=self._OWNER)

        assert content is not None
        names = [part.split(" ")[0] for part in timings.summary().split(", ")]
        assert names == [
            "repo.chapter.load",
            "repo.chapter.find_document_id",
            "repo.document.load",
            "stage.materialize",
            "stage.read_chapter",
        ]


# ---------------------------------------------------------------------------
# ParagraphService
# ---------------------------------------------------------------------------


class TestParagraphService:
    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubParagraphRepo()
        self.uow = StubUnitOfWork()
        self.factory = StubUnitOfWorkFactory(self.uow)
        self.svc = ParagraphService(uow_factory=self.factory, paragraph_repo=self.repo)

    def test_list_by_chapter_empty(self) -> None:
        assert self.svc.list_by_chapter("ch1", owner=self._OWNER) == []

    def test_list_by_chapter_returns_summaries(self) -> None:
        p = Paragraph(id="p1", state=DataState.SYNC)
        self.repo._store["p1"] = p
        result = self.svc.list_by_chapter("ch1", owner=self._OWNER)
        assert result == [{"id": "p1"}]

    def test_get_returns_none_when_missing(self) -> None:
        assert self.svc.get("nonexistent", owner=self._OWNER) is None

    def test_get_returns_paragraph(self) -> None:
        p = Paragraph(id="p1", state=DataState.SYNC)
        self.repo._store["p1"] = p
        assert self.svc.get("p1", owner=self._OWNER) is p

    def test_create_with_sentences(self) -> None:
        s1 = Sentence(id="s1", state=DataState.SYNC)
        p = self.svc.create("p1", content=[s1], chapter_id="ch1", owner=self._OWNER)
        assert p.id == "p1"
        assert p.state == DataState.NEW
        assert len(p.sentences) == 1
        assert self.uow.registered[0][1] == {"chapter_id": "ch1", "owner": self._OWNER}

    def test_update_replaces_sentences(self) -> None:
        s_old = Sentence(id="s_old", state=DataState.SYNC)
        p = Paragraph(id="p1", state=DataState.SYNC)
        p.append_child(s_old)
        self.repo._store["p1"] = p

        s_new = Sentence(id="s_new", state=DataState.NEW)
        result = self.svc.update("p1", content=[s_new], chapter_id="ch1", owner=self._OWNER)
        assert result is p
        assert len(p.sentences) == 1
        assert p.sentences[0].id == "s_new"
        assert p.state == DataState.CHANGED

    def test_update_preserves_existing_sentences(self) -> None:
        s1 = Sentence(id="s1", state=DataState.SYNC)
        p = Paragraph(id="p1", state=DataState.SYNC)
        p.append_child(s1)
        self.repo._store["p1"] = p

        # Same sentence comes back
        s1_again = Sentence(id="s1", state=DataState.SYNC)
        result = self.svc.update("p1", content=[s1_again], chapter_id="ch1", owner=self._OWNER)
        assert result is p
        assert len(p.sentences) == 1

    def test_update_returns_none_when_missing(self) -> None:
        assert self.svc.update("nonexistent", [], chapter_id="ch1", owner=self._OWNER) is None

    def test_delete_returns_false_when_missing(self) -> None:
        self.svc.delete("nonexistent", owner=self._OWNER)

    def test_delete_sets_state(self) -> None:
        p = Paragraph(id="p1", state=DataState.SYNC)
        self.repo._store["p1"] = p
        self.svc.delete("p1", owner=self._OWNER)
        assert p.state == DataState.DELETED

    def test_create_accepts_a_layout(self) -> None:
        p = self.svc.create(
            "p1",
            content=[],
            chapter_id="ch1",
            owner=self._OWNER,
            layout_kind="quoted",
            layout_variant="reading",
        )
        assert (p.layout_kind, p.layout_variant) == ("quoted", "reading")

    def test_update_replaces_the_layout(self) -> None:
        p = Paragraph(id="p1", state=DataState.SYNC)
        self.repo._store["p1"] = p

        result = self.svc.update(
            "p1",
            content=[],
            chapter_id="ch1",
            owner=self._OWNER,
            layout_kind="quoted",
            layout_variant="writing",
        )

        assert result is p
        assert (p.layout_kind, p.layout_variant) == ("quoted", "writing")

    def test_update_rejects_an_inconsistent_layout(self) -> None:
        p = Paragraph(id="p1", state=DataState.SYNC)
        self.repo._store["p1"] = p

        with pytest.raises(ValueError):
            self.svc.update(
                "p1",
                content=[],
                chapter_id="ch1",
                owner=self._OWNER,
                layout_kind="normal",
                layout_variant="reading",
            )


# ---------------------------------------------------------------------------
# SentenceService
# ---------------------------------------------------------------------------


class TestSentenceService:
    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubSentenceRepo()
        self.uow = StubUnitOfWork()
        self.factory = StubUnitOfWorkFactory(self.uow)
        self.svc = SentenceService(uow_factory=self.factory, sentence_repo=self.repo)

    def test_list_by_paragraph_empty(self) -> None:
        assert self.svc.list_by_paragraph("p1", owner=self._OWNER) == []

    def test_list_by_paragraph_returns_summaries(self) -> None:
        s = Sentence(id="s1", state=DataState.SYNC)
        self.repo._store["s1"] = s
        result = self.svc.list_by_paragraph("p1", owner=self._OWNER)
        assert result == [{"id": "s1"}]

    def test_get_returns_none_when_missing(self) -> None:
        assert self.svc.get("nonexistent", owner=self._OWNER) is None

    def test_get_returns_sentence(self) -> None:
        s = Sentence(id="s1", state=DataState.SYNC)
        self.repo._store["s1"] = s
        assert self.svc.get("s1", owner=self._OWNER) is s

    def test_create_with_text(self) -> None:
        s = self.svc.create("s1", text="Hello", paragraph_id="p1", owner=self._OWNER)
        assert s.id == "s1"
        assert s.dirty
        assert self.uow.registered[0][1] == {"paragraph_id": "p1", "owner": self._OWNER}

    def test_update_replaces_text(self) -> None:
        s = Sentence(id="s1", state=DataState.SYNC)
        self.repo._store["s1"] = s

        result = self.svc.update("s1", text="new", paragraph_id="p1", owner=self._OWNER)
        assert result is s
        assert s.dirty

    def test_update_returns_none_when_missing(self) -> None:
        assert self.svc.update("nonexistent", "", paragraph_id="p1", owner=self._OWNER) is None

    def test_delete_returns_false_when_missing(self) -> None:
        self.svc.delete("nonexistent", owner=self._OWNER)

    def test_delete_sets_state(self) -> None:
        s = Sentence(id="s1", state=DataState.SYNC)
        self.repo._store["s1"] = s
        self.svc.delete("s1", owner=self._OWNER)
        assert s.state == DataState.DELETED

    def test_create_accepts_format_runs(self) -> None:
        runs = [FormatRun(0, 5, style=Style.ITALIC)]

        s = self.svc.create("s1", text="Hello", paragraph_id="p1", owner=self._OWNER, format_runs=runs)

        assert s.format_runs == runs
        assert s.dirty

    def test_update_accepts_format_runs(self) -> None:
        s = Sentence(id="s1", state=DataState.SYNC)
        self.repo._store["s1"] = s
        runs = [FormatRun(0, 5, style=Style.ITALIC)]

        result = self.svc.update("s1", text="Hello", paragraph_id="p1", owner=self._OWNER, format_runs=runs)

        assert result is s
        assert s.format_runs == runs


# ---------------------------------------------------------------------------
# Ownership
# ---------------------------------------------------------------------------


_OTHER = "acct-2"


class TestChapterJournalAndRecovery:  # pylint: disable=too-many-public-methods
    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubChapterRepo()
        self.doc_repo = StubDocumentRepo()
        self.uow = StubUnitOfWork(repo=self.repo)
        self.factory = StubUnitOfWorkFactory(self.uow)

    def _service(self, tmp_path) -> ChapterService:
        return ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        )

    def _seed_rename(self, tmp_path, title: str = "Opening 1") -> tuple[DocumentStore, Document, Chapter]:
        doc = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        self.doc_repo._store["d1"] = doc
        ch = Chapter(id="c1", title=title, category="Chapter", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        self.repo.set_index("c1", 0)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_metadata("Faith", DocumentMetadata(title="Faith", author="Paul"))
        store.write_chapter("Faith", "", title, "# front\n\nbody\n", "Chapter")
        store.git_commit("Faith", "materialize: doc")
        return store, doc, ch

    def _rename_record(self, store, from_title: str = "Opening 1", to_title: str = "Wheels") -> JournalRecord:
        record = JournalRecord(
            op="chapter-rename",
            op_id="op-1",
            account_id=self._OWNER,
            document_id="d1",
            payload={
                "chapter_id": "c1",
                "document_title": "Faith",
                "act": "",
                "category": "Chapter",
                "from": from_title,
                "to": to_title,
            },
        )
        store.journal().write(record)
        return record

    def test_rename_writes_then_removes_the_record(self, tmp_path, git_identity, monkeypatch) -> None:  # pylint: disable=unused-argument
        store, _, _ = self._seed_rename(tmp_path)
        svc = self._service(tmp_path)
        written: list[JournalRecord] = []
        original = Journal.write

        def capture(self, record):
            written.append(record)
            return original(self, record)

        monkeypatch.setattr(Journal, "write", capture)

        svc.update("c1", title="Wheels", owner=self._OWNER)

        assert [r.op for r in written] == ["chapter-rename"]
        assert not store.journal().pending()
        assert store.chapter_exists("Faith", "", "Wheels", "Chapter")
        assert not store.chapter_exists("Faith", "", "Opening 1", "Chapter")
        assert self.uow.committed

    def test_rename_failure_leaves_the_record(self, tmp_path, git_identity, monkeypatch) -> None:  # pylint: disable=unused-argument
        store, _, _ = self._seed_rename(tmp_path)
        svc = self._service(tmp_path)

        def boom(*_args, **_kwargs):
            raise SnapshotError("disk full")

        monkeypatch.setattr(DocumentStore, "rename_chapter", boom)
        with pytest.raises(SnapshotError):
            svc.update("c1", title="Wheels", owner=self._OWNER)

        pending = store.journal().pending()
        assert [r.op for r in pending] == ["chapter-rename"]
        assert pending[0].payload["from"] == "Opening 1"
        assert not self.uow.committed
        assert store.chapter_exists("Faith", "", "Opening 1", "Chapter")

    def test_document_service_repairs_a_chapter_record(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _, _ = self._seed_rename(tmp_path)
        self._rename_record(store)
        ch_svc = self._service(tmp_path)
        doc_svc = DocumentService(
            uow_factory=self.factory,
            document_repo=self.doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            chapter_service=ch_svc,
        )

        warnings = doc_svc.recover()

        assert not warnings
        assert store.chapter_exists("Faith", "", "Wheels", "Chapter")
        assert not store.chapter_exists("Faith", "", "Opening 1", "Chapter")
        assert not store.journal().pending()
        assert any(model.title == "Wheels" for model, _ in self.uow.registered)

    def test_renumber_writes_then_removes_the_record(self, tmp_path, git_identity, monkeypatch) -> None:  # pylint: disable=unused-argument
        store, doc, _ = self._seed_rename(tmp_path, title="Opening 2")
        doc.id = "d1"
        second = Chapter(id="c2", title="Opening 3", category="Chapter", state=DataState.SYNC)
        self.repo._store["c2"] = second
        self.repo.set_document("c2", "d1")
        self.repo.set_index("c2", 1)
        store.write_chapter("Faith", "", "Opening 3", "# front\n\nbody\n", "Chapter")
        store.git_commit("Faith", "materialize: doc")
        svc = self._service(tmp_path)
        written: list[JournalRecord] = []
        original = Journal.write

        def capture(self, record):
            written.append(record)
            return original(self, record)

        monkeypatch.setattr(Journal, "write", capture)

        svc.renumber("d1", owner=self._OWNER)

        assert [r.op for r in written] == ["chapter-renumber"]
        assert not store.journal().pending()
        assert store.chapter_exists("Faith", "", "Opening 1", "Chapter")
        assert store.chapter_exists("Faith", "", "Opening 2", "Chapter")
        assert not store.chapter_exists("Faith", "", "Opening 3", "Chapter")

    def test_recover_replays_a_renumber(self, tmp_path, git_identity) -> None:  # pylint: disable=unused-argument
        store, _, _ = self._seed_rename(tmp_path, title="Opening 2")
        second = Chapter(id="c2", title="Opening 3", category="Chapter", state=DataState.SYNC)
        self.repo._store["c2"] = second
        self.repo.set_document("c2", "d1")
        self.repo.set_index("c2", 1)
        store.write_chapter("Faith", "", "Opening 3", "# front\n\nbody\n", "Chapter")
        store.git_commit("Faith", "materialize: doc")
        record = JournalRecord(
            op="chapter-renumber",
            op_id="op-2",
            account_id=self._OWNER,
            document_id="d1",
            payload={
                "document_title": "Faith",
                "entries": [
                    {"id": "c2", "title": "Opening 1"},
                    {"id": "c1", "title": "Opening 2"},
                ],
                "moves": [
                    {"act": "", "category": "Chapter", "old_title": "Opening 2", "new_title": "Opening 1"},
                    {"act": "", "category": "Chapter", "old_title": "Opening 3", "new_title": "Opening 2"},
                ],
            },
        )
        store.journal().write(record)
        ch_svc = self._service(tmp_path)
        doc_svc = DocumentService(
            uow_factory=self.factory,
            document_repo=self.doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            chapter_service=ch_svc,
        )

        warnings = doc_svc.recover()

        assert not warnings
        assert store.chapter_exists("Faith", "", "Opening 1", "Chapter")
        assert store.chapter_exists("Faith", "", "Opening 2", "Chapter")
        assert not store.journal().pending()
        assert self.repo._retitles

    def test_rename_holds_the_exclusive_lock(self) -> None:
        self.repo._store["c1"] = Chapter(id="c1", title="Opening 1", category="Chapter", state=DataState.SYNC)
        self.repo.set_document("c1", "d1")
        locks = _RecordingLocks()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            document_locks=locks,
        )

        svc.update("c1", title="Wheels", owner=self._OWNER)

        assert locks.calls == ["d1"]

    def test_renumber_holds_the_exclusive_lock(self) -> None:
        self.repo._store["c1"] = Chapter(id="c1", title="Opening 2", category="Chapter", state=DataState.SYNC)
        self.repo.set_document("c1", "d1")
        self.doc_repo._store["d1"] = Document(id="d1", title="Faith", author="A", owner=self._OWNER, state=DataState.SYNC)
        locks = _RecordingLocks()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            document_locks=locks,
        )

        svc.renumber("d1", owner=self._OWNER)

        assert locks.calls == ["d1"]

    def test_delete_holds_the_exclusive_lock(self) -> None:
        self.repo._store["c1"] = Chapter(id="c1", title="Opening 1", category="Chapter", state=DataState.SYNC)
        self.repo.set_document("c1", "d1")
        locks = _RecordingLocks()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=self.doc_repo,
            document_locks=locks,
        )

        svc.delete("c1", owner=self._OWNER)

        assert locks.calls == ["d1"]

    def test_open_holds_the_shared_lock(self, tmp_path, nlp, doc_repo, git_identity) -> None:  # pylint: disable=unused-argument
        ch = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = ch
        self.repo.set_document("c1", "d1")
        doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)
        store = DocumentStore(base_dir=tmp_path, account_id=self._OWNER)
        store.write_chapter("Faith", "", "Intro", "# Intro\n\nbody\n")
        store.git_commit("Faith", "materialize: doc")
        locks = _RecordingLocks()
        svc = ChapterService(
            uow_factory=self.factory,
            chapter_repo=self.repo,
            document_repo=doc_repo,
            document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
            nlp=nlp,
            document_locks=locks,
        )

        svc.open_document("c1", owner=self._OWNER, readonly=True)

        assert locks.shared_calls == ["d1"]


class TestChapterServiceOwnership:
    """A chapter is only ever the caller's when the caller's account owns its document.

    The graph is the only record of that, so every chapter path has to ask the
    repository scoped to the caller. Getting this wrong is not a slow leak of another
    account's prose — it is a write, because the repository's MERGE would attach a
    chapter to a document the caller does not own and answer as if it had worked.
    """

    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubChapterRepo()
        self.doc_repo = StubDocumentRepo()
        self.uow = StubUnitOfWork()
        self.svc = ChapterService(uow_factory=StubUnitOfWorkFactory(self.uow), chapter_repo=self.repo, document_repo=self.doc_repo)
        self.chapter = Chapter(id="c1", title="Intro", state=DataState.SYNC)
        self.repo._store["c1"] = self.chapter
        self.repo.set_document("c1", "d1")
        self.doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=self._OWNER, state=DataState.SYNC)

    def _steal(self) -> None:
        """Make the chapter and its document belong to another account."""
        self.repo.own_as("c1", _OTHER)
        self.doc_repo._store["d1"] = Document(id="d1", title="Faith", author="Paul", owner=_OTHER, state=DataState.SYNC)

    def test_get_hides_another_accounts_chapter(self) -> None:
        self._steal()

        assert self.svc.get("c1", owner=_OTHER) is self.chapter
        assert self.svc.get("c1", owner=self._OWNER) is None

    def test_list_by_document_hides_another_accounts_chapters(self) -> None:
        self._steal()

        assert self.svc.list_by_document("d1", owner=self._OWNER) == []
        assert [row["id"] for row in self.svc.list_by_document("d1", owner=_OTHER)] == ["c1"]

    def test_create_refuses_a_document_owned_by_someone_else(self) -> None:
        self._steal()

        with pytest.raises(DocumentNotFoundError):
            self.svc.create("c2", title="Two", document_id="d1", owner=self._OWNER)

        assert not self.uow.registered

    def test_update_ignores_another_accounts_chapter(self) -> None:
        self._steal()

        assert self.svc.update("c1", title="Hijacked", owner=self._OWNER) is None
        assert self.chapter.title == "Intro"
        assert not self.uow.registered

    def test_delete_ignores_another_accounts_chapter(self) -> None:
        self._steal()

        assert self.svc.delete("c1", owner=self._OWNER) is False
        assert self.chapter.state == DataState.SYNC
        assert not self.uow.registered

    def test_move_ignores_another_accounts_chapter(self) -> None:
        self._steal()

        assert self.svc.move("c1", None, owner=self._OWNER) is None
        assert not self.repo._reorders

    def test_open_ignores_another_accounts_chapter(self) -> None:
        self._steal()

        assert self.svc.open("c1", owner=self._OWNER) is None

    def test_open_document_ignores_another_accounts_chapter(self) -> None:
        self._steal()

        assert self.svc.open_document("c1", owner=self._OWNER) is None

    def test_save_document_ignores_another_accounts_chapter(self) -> None:
        self._steal()

        assert self.svc.save_document("c1", "text", owner=self._OWNER) is None

    def test_every_call_carries_the_calling_account(self) -> None:
        self.svc.list_by_document("d1", owner=self._OWNER)
        self.svc.get("c1", owner=self._OWNER)
        self.svc.move("c1", None, owner=self._OWNER)
        self.svc.update("c1", title="Renamed", owner=self._OWNER)

        assert self.repo.owner_calls
        assert {owner for _, owner in self.repo.owner_calls} == {self._OWNER}


class TestParagraphServiceOwnership:
    """A paragraph hangs under a chapter, and its chapter under a document, so the
    same question is asked one hop further down."""

    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubParagraphRepo()
        self.uow = StubUnitOfWork()
        self.svc = ParagraphService(uow_factory=StubUnitOfWorkFactory(self.uow), paragraph_repo=self.repo)
        self.para = Paragraph(id="p1", state=DataState.SYNC)
        self.repo._store["p1"] = self.para
        self.repo.own_as("ch1", self._OWNER)

    def test_get_hides_another_accounts_paragraph(self) -> None:
        self.repo.own_as("p1", _OTHER)

        assert self.svc.get("p1", owner=self._OWNER) is None
        assert self.svc.get("p1", owner=_OTHER) is self.para

    def test_list_by_chapter_hides_another_accounts_paragraphs(self) -> None:
        self.repo.own_as("p1", _OTHER)

        assert self.svc.list_by_chapter("ch1", owner=self._OWNER) == []

    def test_create_refuses_a_chapter_owned_by_someone_else(self) -> None:
        self.repo.own_as("ch1", _OTHER)

        with pytest.raises(ChapterNotFoundError):
            self.svc.create("p2", content=[Sentence(id="s1", state=DataState.SYNC)], chapter_id="ch1", owner=self._OWNER)

        assert not self.uow.registered

    def test_update_ignores_another_accounts_paragraph(self) -> None:
        self.repo.own_as("p1", _OTHER)

        assert self.svc.update("p1", content=[], owner=self._OWNER) is None
        assert not self.uow.registered

    def test_delete_ignores_another_accounts_paragraph(self) -> None:
        self.repo.own_as("p1", _OTHER)

        assert self.svc.delete("p1", owner=self._OWNER) is False
        assert self.para.state == DataState.SYNC
        assert not self.uow.registered

    def test_every_call_carries_the_calling_account(self) -> None:
        self.svc.list_by_chapter("ch1", owner=self._OWNER)
        self.svc.get("p1", owner=self._OWNER)
        self.svc.delete("p1", owner=self._OWNER)

        assert self.repo.owner_calls
        assert {owner for _, owner in self.repo.owner_calls} == {self._OWNER}


class TestSentenceServiceOwnership:
    """A sentence is the deepest node below a document, so it is scoped the same way."""

    _OWNER = "acct-1"

    def setup_method(self) -> None:
        self.repo = StubSentenceRepo()
        self.uow = StubUnitOfWork()
        self.svc = SentenceService(uow_factory=StubUnitOfWorkFactory(self.uow), sentence_repo=self.repo)
        self.sent = Sentence(id="s1", state=DataState.SYNC)
        self.repo._store["s1"] = self.sent
        self.repo.own_as("p1", self._OWNER)

    def test_get_hides_another_accounts_sentence(self) -> None:
        self.repo.own_as("s1", _OTHER)

        assert self.svc.get("s1", owner=self._OWNER) is None
        assert self.svc.get("s1", owner=_OTHER) is self.sent

    def test_list_by_paragraph_hides_another_accounts_sentences(self) -> None:
        self.repo.own_as("s1", _OTHER)

        assert self.svc.list_by_paragraph("p1", owner=self._OWNER) == []

    def test_create_refuses_a_paragraph_owned_by_someone_else(self) -> None:
        self.repo.own_as("p1", _OTHER)

        with pytest.raises(ParagraphNotFoundError):
            self.svc.create("s2", text="new text", paragraph_id="p1", owner=self._OWNER)

        assert not self.uow.registered

    def test_update_ignores_another_accounts_sentence(self) -> None:
        self.repo.own_as("s1", _OTHER)

        assert self.svc.update("s1", text="new", paragraph_id="p1", owner=self._OWNER) is None
        assert not self.uow.registered

    def test_delete_ignores_another_accounts_sentence(self) -> None:
        self.repo.own_as("s1", _OTHER)

        assert self.svc.delete("s1", owner=self._OWNER) is False
        assert self.sent.state == DataState.SYNC
        assert not self.uow.registered

    def test_every_call_carries_the_calling_account(self) -> None:
        self.svc.list_by_paragraph("p1", owner=self._OWNER)
        self.svc.get("s1", owner=self._OWNER)
        self.svc.delete("s1", owner=self._OWNER)

        assert self.repo.owner_calls
        assert {owner for _, owner in self.repo.owner_calls} == {self._OWNER}


def test_rechecking_dialogue_outdates_the_document_and_schedules_one_job_without_model_work() -> None:
    mentions_scheduler, attribution_scheduler, sentence_repo = MagicMock(), MagicMock(), MagicMock()
    svc = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=MagicMock(),
        mentions_repo=MagicMock(),
        mentions_sentence_repo=sentence_repo,
        mentions_scheduler=mentions_scheduler,
        attribution_scheduler=attribution_scheduler,
    )

    svc.recheck_dialogue("d1", owner="acct-1")

    sentence_repo.outdate_document_dialogue.assert_called_once_with("d1", owner="acct-1")
    _key, make_job = mentions_scheduler.schedule.call_args.args
    job = make_job()
    assert (job.document_id, job.recheck_dialogue) == ("d1", True)
    attribution_scheduler.schedule.assert_not_called()


def test_rechecking_dialogue_does_nothing_without_the_mention_repositories() -> None:
    mentions_scheduler = MagicMock()
    svc = ChapterService(uow_factory=MagicMock(), chapter_repo=MagicMock(), mentions_scheduler=mentions_scheduler)

    svc.recheck_dialogue("d1", owner="acct-1")

    mentions_scheduler.schedule.assert_not_called()
