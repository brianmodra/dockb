"""Service layer connecting API requests to models and repositories.

Each service handles CRUD operations for one entity type.  Read operations
go directly through the repository; write operations modify in-memory
models, register them with the UnitOfWork, and commit.

Paragraph and Sentence services support an optional ``session_context``
that enables async processing (DeleteJob + ReconstructJob + CommitJob)
when content is provided.  Without a session context, content changes
commit synchronously.
"""

# pylint: disable=too-many-lines

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Protocol

from dockb.dialogue_quotes import DialogueQuotes, NewDocumentQuotes, default_new_document_quotes
from dockb.exceptions import (
    ChapterAfterNotFoundError,
    ChapterAnalysisUnavailableError,
    ChapterCategoryMismatchError,
    ChapterNotFoundError,
    DocumentNotFoundError,
    DocumentOwnershipError,
    DuplicateTitleError,
    ParagraphNotFoundError,
    UnreadableChapterError,
)
from dockb.infrastructure.accounts.pending_work import (
    CHAPTER_ATTRIBUTION,
    CHAPTER_PASSAGES,
    CHAPTER_POV,
    CHAPTER_RETRY,
    CHAPTER_VOICES,
    DOCUMENT_JUDGE,
    PendingWork,
)
from dockb.infrastructure.document_store.journal import JournalRecord
from dockb.infrastructure.document_store.store import ChapterRename, DocumentMetadata
from dockb.infrastructure.markdown import front_matter
from dockb.infrastructure.markdown import writer as markdown_writer
from dockb.infrastructure.markdown.writer import SpeakerMark
from dockb.models.base import DataState
from dockb.models.chapter import Chapter, Gender, name_entries, name_words
from dockb.models.document import Document
from dockb.models.formatting import FormatRun, LayoutKind, LayoutVariant, validate_layout
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.narrative_perspectives import validate_narrative_perspective
from dockb.services.attribution_scheduler import AfterHoursScheduler
from dockb.services.chapter_analysis import ChapterAnalysis
from dockb.services.chapter_front_matter import (
    CharacterAttributes,
    replace_character_front_matter,
    write_back_chapter_file,
    write_mentions_markup,
)
from dockb.services.chapter_front_matter import set_pov as apply_set_pov
from dockb.services.chapter_renumber import plan_renumber
from dockb.services.character_presence import CharacterPresence, count_presence
from dockb.services.dialogue_pipeline import expected_speaker_marks
from dockb.services.document_locks import DocumentLocks
from dockb.services.ellipses import tidy_ellipses
from dockb.services.markdown_import import ChapterImportSummary, apply_chapter_file
from dockb.services.mention_rechecks import mark_character_mentions_outdated
from dockb.services.mentions import (
    DocumentMentionsJob,
    MentionsJob,
    judge_document_mentions,
    mentions_titles_by_paragraph,
)
from dockb.services.mentions_scheduler import MentionsScheduler
from dockb.services.semantics.async_reconstructor import AsyncReconstructor
from dockb.services.semantics.commit_job import CommitJob
from dockb.services.structured_attribution import evaluate_chapter_structured_attribution, has_model_key
from dockb.services.utterances import speaker_markup, spoken_by_chapter
from dockb.services.word_frequency_report import word_frequency_report
from dockb.services.word_match import word_pattern
from dockb.timing import measure

if TYPE_CHECKING:
    from spacy.language import Language

    from dockb.infrastructure.document_store.factory import DocumentStoreFactory
    from dockb.infrastructure.document_store.store import DocumentStore
    from dockb.infrastructure.neo4j.unit_of_work_factory import UnitOfWorkFactory
    from dockb.repositories.chapter_repository import ChapterRepository
    from dockb.repositories.document_repository import DocumentRepository
    from dockb.repositories.paragraph_repository import ParagraphRepository
    from dockb.repositories.sentence_repository import SentenceRepository
    from dockb.services.session_context import SessionContext

logger = logging.getLogger(__name__)


class _MatchingIdentity(NamedTuple):
    """What decides which text names the character; the gender does, because "Miss Adams" names only a woman."""

    first_name: str
    surname: str
    middle_names: tuple[str, ...]
    nicknames: tuple[str, ...]
    gender: Gender | None

    def names(self) -> list[str]:
        """Every name that can identify the character."""
        return name_entries(
            Chapter(first_name=self.first_name, surname=self.surname, middle_names=list(self.middle_names), nicknames=list(self.nicknames))
        )


def _matching_identity(chapter: Chapter) -> _MatchingIdentity:
    return _MatchingIdentity(chapter.first_name, chapter.surname, tuple(chapter.middle_names), tuple(chapter.nicknames), chapter.gender)


class PovRecordEraser(Protocol):  # pylint: disable=too-few-public-methods
    """The account store's view that deletions need."""

    def delete_pov_records(self, chapter_ids: list[str]) -> None:
        """Remove every kept point-of-view analysis and ignored sentence of the chapters."""


class ExportChoiceEraser(Protocol):  # pylint: disable=too-few-public-methods
    """The account store's view that deleting a document needs."""

    def forget_last_export_template(self, document_id: str) -> None:
        """Remove the record of the template the document was last exported with."""


class SavedChapterPovAnalysis(Protocol):  # pylint: disable=too-few-public-methods
    """The point-of-view analysis that a saved chapter waits for."""

    def analyse_saved_chapter(self, chapter_id: str, *, owner: str) -> None:
        """Judge the chapter's paragraphs not yet judged, if its document asks for that."""


class PassageIndex(Protocol):  # pylint: disable=too-few-public-methods
    """The index for search by meaning that a saved chapter waits for."""

    def index_chapter(self, chapter_id: str, *, owner: str) -> int:
        """Index what the chapter still lacks."""


class SavedChapterVoiceAnalysis(Protocol):  # pylint: disable=too-few-public-methods
    """The voice analysis that a saved chapter waits for."""

    def analyse_saved_chapter(self, document_id: str, chapter_id: str, *, owner: str) -> None:
        """Score the chapter's new and changed lines."""


_POV_WORK_KEY_PREFIX = "pov:"
_PASSAGES_WORK_KEY_PREFIX = "passages:"
_VOICES_WORK_KEY_PREFIX = "voices:"
_RETRY_WORK_KEY_PREFIX = "retry:"
_DIALOGUE_RECHECK_KEY_PREFIX = "dialogue:"


def _forget_pov_records(store: PovRecordEraser | None, chapter_ids: list[str]) -> None:
    """Remove deleted chapters' point-of-view records; a failure is only logged, because the chapters are already gone."""
    if store is None:
        return
    try:
        store.delete_pov_records(chapter_ids)
    except sqlite3.Error:
        logger.exception("Could not remove the point-of-view records of deleted chapters")


def _forget_export_choice(store: ExportChoiceEraser | None, document_id: str) -> None:
    """Remove a deleted document's last-used template; a failure is only logged, because the document is already gone."""
    if store is None:
        return
    try:
        store.forget_last_export_template(document_id)
    except sqlite3.Error:
        logger.exception("Could not remove the last export template of a deleted document")


@dataclass
class ChapterSaveResult:
    """What saving a chapter's owned markdown file returned: canonical text plus a change summary."""

    content: str
    summary: ChapterImportSummary


# ---------------------------------------------------------------------------
# Document Service
# ---------------------------------------------------------------------------


class DocumentService:
    """CRUD operations for Document entities, always scoped to one owning account.

    Every method takes the account id it is acting for. There is no unscoped
    entry point, so a caller cannot reach another account's document by forgetting to
    pass one: an id that *owner* does not own reads as absent.
    """

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        uow_factory: UnitOfWorkFactory,
        document_repo: DocumentRepository,
        document_store_factory: DocumentStoreFactory | None = None,
        nlp: Language | None = None,
        document_locks: DocumentLocks | None = None,
        chapter_service: ChapterService | None = None,
        pov_analyses: PovRecordEraser | None = None,
        new_document_quotes: NewDocumentQuotes = default_new_document_quotes,
        export_choices: ExportChoiceEraser | None = None,
    ) -> None:
        self._new_document_quotes = new_document_quotes
        self._export_choices = export_choices
        self._uow_factory = uow_factory
        self._document_repo = document_repo
        self._document_store_factory = document_store_factory
        self._nlp = nlp
        self._document_locks = document_locks or DocumentLocks()
        self._chapter_service = chapter_service
        self._pov_analyses = pov_analyses

    def _store(self, owner: str) -> DocumentStore | None:
        """Return *owner*'s document store, or None when no store is configured."""
        if self._document_store_factory is None:
            return None
        return self._document_store_factory.for_account(owner)

    @staticmethod
    def _metadata_of(document: Document) -> DocumentMetadata:
        return DocumentMetadata(
            title=document.title,
            author=document.author,
            narrative_perspective=document.narrative_perspective,
            dialogue_quotes=document.dialogue_quotes,
            header_name=document.header_name,
        )

    def list_all(self, *, owner: str) -> list[dict[str, Any]]:
        """Return lightweight summaries for every document *owner* owns."""
        return self._document_repo.list_all(owner)

    def get(self, document_id: str, *, owner: str) -> Document | None:
        """Load a full document hierarchy, or None when *owner* does not own it."""
        return self._document_repo.load(document_id, owner)

    def get_attrs(self, document_id: str, *, owner: str) -> dict[str, Any] | None:
        """Return a document's attrs only, without loading the hierarchy or touching the store.

        Mirrors the expensive ``get``/``open`` paths but reads just the document
        node; it materializes nothing and writes no file tree, which keeps the
        settings dialog cheap.
        """
        return self._document_repo.load_attrs(document_id, owner)

    def get_info(self, document_id: str, *, owner: str) -> dict[str, int] | None:
        """Return statistics about a document, or None when *owner* does not own it.

        Currently reports only the word count, read straight from the graph with a
        count of word tokens — no chapter hydration and no file-tree writes. More
        statistics join the dict as they are needed.
        """
        word_count = self._document_repo.count_words(document_id, owner)
        if word_count is None:
            return None
        return {"word_count": word_count}

    def open(self, document_id: str, *, owner: str) -> Document | None:
        """Load a document, materializing its owned file tree when absent.

        When a store is configured and the document's directory does not exist
        yet, the tree (metadata + one chapter file per graph chapter) is
        serialized from the graph and committed to git; otherwise the metadata
        file is refreshed from the graph. The document is then returned.

        Returns None when *owner* does not own the document, and writes nothing —
        the tree belongs to whoever does own it.
        """
        doc = self._document_repo.load(document_id, owner)
        if doc is None:
            return None
        store = self._store(owner)
        if store is not None:
            if not store.document_exists(doc.title):
                self._materialize(store, doc)
            else:
                store.write_metadata(doc.title, self._metadata_of(doc))
        return doc

    def _materialize(self, store: DocumentStore, doc: Document) -> None:
        """Write the document's owned tree from the graph and git-commit it.

        A chapter's `pov` is stored in the graph as the character chapter's **id**;
        the front matter carries the character's **title** instead, resolved here
        from the document's own character chapters — a pov id that resolves to
        nothing (the character chapter was deleted) writes no pov line at all.
        """
        titles = {chapter.id: chapter.title for chapter in doc.chapters if chapter.category == "Character"}
        store.write_metadata(doc.title, self._metadata_of(doc))
        for chapter in doc.chapters:
            attrs: dict[str, object] = {"id": chapter.id, "title": chapter.title}
            if chapter.act:
                attrs["act"] = chapter.act
            attrs["category"] = chapter.category
            pov_title = titles.get(chapter.pov, "")
            if pov_title:
                attrs["pov"] = pov_title
            content = markdown_writer.render_chapter_markdown(chapter, self._nlp, attrs=attrs)
            store.write_chapter(doc.title, chapter.act, chapter.title, content, chapter.category)
        store.git_commit(doc.title, f"materialize: {doc.id[:8]}")

    def create(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        self,
        document_id: str,
        title: str,
        author: str,
        owner: str,
        narrative_perspective: str = "",
        nightly_attribution: bool = False,
        nightly_pov_analysis: bool = False,
        nightly_passage_index: bool = False,
        nightly_voice_analysis: bool = False,
        pov_suggestions: bool = False,
        dialogue_quotes: DialogueQuotes | None = None,
        header_name: str | None = None,
    ) -> Document:
        """Create a new empty document owned by *owner* and commit it.

        A case-insensitive title match against *owner*'s documents is rejected, so two
        accounts may each hold a document with the same title. The server-owned metadata
        file for the document is materialized when a document store is configured.
        *dialogue_quotes* left out takes the kind the account chose for new documents.

        Raises DocumentOwnershipError when *owner* is blank, before anything is
        written: a document with no account has no directory to keep its manuscript
        in, and a node committed first would belong to nobody.
        """
        if not owner or not owner.strip():
            raise DocumentOwnershipError("an account id is required to create a document")
        narrative_perspective = validate_narrative_perspective(narrative_perspective)
        if any(str(row.get("title") or "").lower() == title.lower() for row in self._document_repo.list_all(owner)):
            raise DuplicateTitleError(title)

        doc = Document(
            id=document_id,
            title=title,
            author=author,
            owner=owner,
            narrative_perspective=narrative_perspective,
            nightly_attribution=nightly_attribution,
            nightly_pov_analysis=nightly_pov_analysis,
            nightly_passage_index=nightly_passage_index,
            nightly_voice_analysis=nightly_voice_analysis,
            pov_suggestions=pov_suggestions,
            dialogue_quotes=dialogue_quotes or self._new_document_quotes(owner),
            header_name=header_name or "",
            state=DataState.NEW,
        )
        uow = self._uow_factory.get_unit_of_work()
        uow.register(doc)
        uow.commit()
        store = self._store(owner)
        if store is not None:
            store.write_metadata(title, self._metadata_of(doc))
        return doc

    def update(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        self,
        document_id: str,
        title: str,
        author: str,
        owner: str,
        narrative_perspective: str = "",
        nightly_attribution: bool = False,
        nightly_pov_analysis: bool = False,
        nightly_passage_index: bool = False,
        nightly_voice_analysis: bool = False,
        pov_suggestions: bool = False,
        dialogue_quotes: DialogueQuotes | None = None,
        header_name: str | None = None,
    ) -> Document | None:
        """Update document attrs, renaming the owned tree and refreshing the graph.

        Returns None when *owner* does not own the document, which is deliberately the
        same answer as when no such document exists. *dialogue_quotes* or *header_name*
        left out keeps the document's own, and changed quotes make the document's
        dialogue be found again in the background. Turning *nightly_passage_index* on
        schedules the whole book to be indexed after hours. A title change with a document
        store is journaled before anything moves: the record names the old and new
        titles, so a crash between the git mv and the graph commit is repaired at the
        next boot by ``recover``. Without a store, or when the title is unchanged,
        there is no cross-store state to repair and the graph commits directly. The
        whole update runs under the document's exclusive lock, so a structural rename
        never interleaves with a save of one of its chapters.
        """
        with self._document_locks.exclusive(document_id):
            may_start_work = dialogue_quotes is not None or nightly_passage_index
            before = self._document_repo.load_attrs(document_id, owner) if may_start_work else None
            doc = self._update(
                document_id,
                title,
                author,
                owner,
                narrative_perspective,
                nightly_attribution,
                nightly_pov_analysis,
                nightly_passage_index,
                nightly_voice_analysis,
                pov_suggestions,
                dialogue_quotes,
                header_name,
            )
        if doc is not None and before is not None and self._chapter_service is not None:
            if before["dialogue_quotes"] != doc.dialogue_quotes:
                self._chapter_service.recheck_dialogue(document_id, owner=owner)
            if doc.nightly_passage_index and not before["nightly_passage_index"]:
                self._chapter_service.index_every_chapter(document_id, owner=owner)
        return doc

    def _update(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        self,
        document_id: str,
        title: str,
        author: str,
        owner: str,
        narrative_perspective: str = "",
        nightly_attribution: bool = False,
        nightly_pov_analysis: bool = False,
        nightly_passage_index: bool = False,
        nightly_voice_analysis: bool = False,
        pov_suggestions: bool = False,
        dialogue_quotes: DialogueQuotes | None = None,
        header_name: str | None = None,
    ) -> Document | None:
        doc = self._document_repo.load(document_id, owner)
        if doc is None:
            return None
        narrative_perspective = validate_narrative_perspective(narrative_perspective)
        for row in self._document_repo.list_all(owner):
            if row["id"] != document_id and str(row.get("title") or "").lower() == title.lower():
                raise DuplicateTitleError(title)
        old_title = doc.title
        doc.title = title
        doc.author = author
        doc.narrative_perspective = narrative_perspective
        doc.nightly_attribution = nightly_attribution
        doc.nightly_pov_analysis = nightly_pov_analysis
        doc.nightly_passage_index = nightly_passage_index
        doc.nightly_voice_analysis = nightly_voice_analysis
        doc.pov_suggestions = pov_suggestions
        doc.dialogue_quotes = dialogue_quotes or doc.dialogue_quotes
        doc.header_name = doc.header_name if header_name is None else header_name
        doc.state = DataState.CHANGED
        store = self._store(owner)
        uow = self._uow_factory.get_unit_of_work()
        uow.register(doc)
        if store is None or title == old_title:
            uow.commit()
            if store is not None:
                store.write_metadata(title, self._metadata_of(doc))
                store.git_commit(title, f"update: document {document_id[:8]}")
            return doc
        journal = store.journal()
        record = JournalRecord.new(
            "document-rename",
            account_id=owner,
            document_id=document_id,
            payload={"from": old_title, "to": title},
        )
        journal.write(record)
        store.rename_document(old_title, title)
        uow.commit()
        store.write_metadata(title, self._metadata_of(doc))
        store.git_commit(title, f"update: document {document_id[:8]}")
        journal.remove(record.op_id)
        return doc

    def recover(self) -> list[str]:
        """Drain every account's intent journal, driving each record to its end state.

        Idempotent: a record whose operation already completed is a no-op, so this is
        safe to run on every boot. Returns human-readable warnings for records that
        could not be applied; those are quarantined rather than silently dropped, and
        never stop the remaining records from being replayed.
        """
        factory = self._document_store_factory
        if factory is None:
            return []
        warnings: list[str] = []
        for account_id in factory.journal_accounts():
            journal = factory.journal_for(account_id)
            for record in journal.pending():
                try:
                    self._recover_record(record)
                except Exception as exc:  # pylint: disable=broad-except
                    journal.quarantine(record.op_id)
                    warning = f"journal record {record.op_id} ({record.op}) for {account_id}: {exc}"
                    logger.warning(warning)
                    warnings.append(warning)
                else:
                    journal.remove(record.op_id)
        return warnings

    def _recover_record(self, record: JournalRecord) -> None:
        """Apply one journal record's desired end state."""
        if record.op == "document-rename":
            self._recover_document_rename(record)
            return
        if record.op in ("chapter-rename", "chapter-renumber"):
            if self._chapter_service is None:
                raise ValueError(f"{record.op!r} record needs a chapter service")
            self._chapter_service.recover_record(record)
            return
        raise ValueError(f"unknown journal operation {record.op!r}")

    def _recover_document_rename(self, record: JournalRecord) -> None:
        """Drive a document rename to ``payload['to']`` across the store and the graph.

        The git mv is idempotent only when the source is already gone; two existing
        directories are ambiguous and raise, which quarantines the record. Metadata is
        always refreshed from the graph so an author change that landed in the graph
        but not on disk is healed too.
        """
        from_title = record.payload.get("from")
        to_title = record.payload.get("to")
        if not from_title or not to_title:
            raise ValueError("document-rename record needs both 'from' and 'to'")
        factory = self._document_store_factory
        if factory is None:
            raise RuntimeError("a document store is required to replay a rename")
        store = factory.for_account(record.account_id)
        store.rename_document(from_title, to_title)
        shell = self._document_repo.load_shell(record.document_id, record.account_id)
        if shell is None:
            return
        if shell.title != to_title:
            doc = Document(
                id=record.document_id,
                title=to_title,
                author=shell.author,
                owner=record.account_id,
                narrative_perspective=shell.narrative_perspective,
                nightly_attribution=shell.nightly_attribution,
                nightly_pov_analysis=shell.nightly_pov_analysis,
                nightly_passage_index=shell.nightly_passage_index,
                nightly_voice_analysis=shell.nightly_voice_analysis,
                pov_suggestions=shell.pov_suggestions,
                dialogue_quotes=shell.dialogue_quotes,
                header_name=shell.header_name,
                state=DataState.CHANGED,
            )
            uow = self._uow_factory.get_unit_of_work()
            uow.register(doc)
            uow.commit()
        store.write_metadata(to_title, replace(self._metadata_of(shell), title=to_title))
        store.git_commit(to_title, f"recover: document {record.document_id[:8]}")

    def delete(self, document_id: str, *, owner: str) -> bool:
        """Delete a document: remove its owned store tree, then the graph subtree.

        The store directory (``git rm`` + commit) goes first so a failure leaves
        the graph intact for a retry. The graph DELETED write cascades to every
        chapter, paragraph, sentence, and token. Returns False when *owner* does not
        own the document, leaving both the tree and the graph untouched. The whole
        delete holds the document's exclusive lock.
        """
        doc = self._document_repo.load(document_id, owner)
        if doc is None:
            return False
        with self._document_locks.exclusive(document_id):
            store = self._store(owner)
            if store is not None:
                store.remove_document(doc.title)
            doc.state = DataState.DELETED
            uow = self._uow_factory.get_unit_of_work()
            uow.register(doc)
            uow.commit()
        _forget_pov_records(self._pov_analyses, [chapter.id for chapter in doc.chapters])
        _forget_export_choice(self._export_choices, document_id)
        return True


# ---------------------------------------------------------------------------
# Chapter Service
# ---------------------------------------------------------------------------


def _row_category(row: dict[str, str | int]) -> str:
    """Return a list-row's category, defaulting old rows to ``Chapter``."""
    return str(row.get("category") or "Chapter")


def _crosses_category(members: list[dict[str, str | int]], mover: Chapter, after_chapter_id: str | None) -> bool:
    """Return whether *mover* would land outside its own category.

    Landing after a same-category chapter stays inside the block. Landing
    after a different category is allowed only at the front of the mover's
    own block — the following sibling (ignoring the mover) is the same
    category. Moving first crosses when the chapter it would precede is a
    different category.
    """
    mover_category = mover.category or "Chapter"
    without_mover = [row for row in members if str(row["id"]) != mover.id]
    if after_chapter_id is None:
        return bool(without_mover) and _row_category(without_mover[0]) != mover_category
    after_index = next((index for index, row in enumerate(without_mover) if str(row["id"]) == after_chapter_id), None)
    if after_index is None or _row_category(without_mover[after_index]) == mover_category:
        return False
    following = without_mover[after_index + 1] if after_index + 1 < len(without_mover) else None
    return following is None or _row_category(following) != mover_category


@dataclass(frozen=True)
class ManuscriptFiles:
    """A document's shell, its chapter list rows, and the file content of some of its chapters by id."""

    document: Document
    rows: list[dict[str, object]]
    markdown: dict[str, str]


# The editor stays locked while it waits. The model call itself stops after two
# minutes; the rest allows for other chapters' work ahead of it in the queue.
_ANALYSIS_TIMEOUT_SECONDS = 600.0


class ChapterService:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """CRUD operations for Chapter entities."""

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        self,
        uow_factory: UnitOfWorkFactory,
        chapter_repo: ChapterRepository,
        document_repo: DocumentRepository | None = None,
        document_store_factory: DocumentStoreFactory | None = None,
        nlp: Language | None = None,
        mentions_repo: Any | None = None,
        session_context: SessionContext | None = None,
        mentions_scheduler: MentionsScheduler | None = None,
        mentions_chapter_repo: ChapterRepository | None = None,
        mentions_sentence_repo: Any | None = None,
        attribution_scheduler: AfterHoursScheduler | None = None,
        document_locks: DocumentLocks | None = None,
        pov_analyses: PovRecordEraser | None = None,
        pov_analysis: SavedChapterPovAnalysis | None = None,
        passage_indexer: PassageIndex | None = None,
        voice_analysis: SavedChapterVoiceAnalysis | None = None,
    ) -> None:
        self._voice_analysis = voice_analysis
        self._passage_indexer = passage_indexer
        self._pov_analyses = pov_analyses
        self._pov_analysis = pov_analysis
        self._uow_factory = uow_factory
        self._chapter_repo = chapter_repo
        self._document_repo = document_repo
        self._document_store_factory = document_store_factory
        self._nlp = nlp
        self._mentions_repo = mentions_repo
        # The background mention evaluation reads through its own repositories
        # (wired on a separate session in production) so it never contends with
        # the request path; tests that omit them fall back to the request repos.
        self._mentions_chapter_repo = mentions_chapter_repo if mentions_chapter_repo is not None else chapter_repo
        self._mentions_sentence_repo = mentions_sentence_repo
        self._mentions_scheduler = mentions_scheduler or MentionsScheduler()
        self._attribution_scheduler = attribution_scheduler or AfterHoursScheduler()
        self._session_context = session_context
        self._document_locks = document_locks or DocumentLocks()
        self._save_locks: dict[str, threading.Lock] = {}
        self._save_users: dict[str, int] = {}
        self._save_registry_guard = threading.Lock()

    def recover_record(self, record: JournalRecord) -> None:
        """Apply one chapter-scoped journal record's desired end state."""
        if record.op == "chapter-rename":
            self._recover_chapter_rename(record)
            return
        if record.op == "chapter-renumber":
            self._recover_chapter_renumber(record)
            return
        raise ValueError(f"unknown journal operation {record.op!r}")

    def _recover_chapter_rename(self, record: JournalRecord) -> None:
        """Drive a chapter rename to ``payload['to']`` across the store and the graph."""
        payload = record.payload
        chapter_id = payload.get("chapter_id")
        document_title = payload.get("document_title")
        from_title = payload.get("from")
        to_title = payload.get("to")
        if not (chapter_id and document_title and from_title and to_title):
            raise ValueError("chapter-rename record is incomplete")
        factory = self._document_store_factory
        if factory is None:
            raise RuntimeError("a document store is required to replay a chapter rename")
        store = factory.for_account(record.account_id)
        act = str(payload.get("act") or "")
        category = str(payload.get("category") or "Chapter")
        store.rename_chapter(document_title, act, from_title, to_title, category)
        ch = self._chapter_repo.load(chapter_id, record.account_id)
        if ch is not None and ch.title != to_title:
            ch.title = to_title
            ch.state = DataState.CHANGED
            uow = self._uow_factory.get_unit_of_work()
            uow.register(ch, document_id=record.document_id or "", owner=record.account_id)
            uow.commit()

    def _recover_chapter_renumber(self, record: JournalRecord) -> None:
        """Drive a chapter renumber to its planned titles across the store and the graph."""
        payload = record.payload
        document_title = payload.get("document_title")
        if not document_title:
            raise ValueError("chapter-renumber record is incomplete")
        factory = self._document_store_factory
        if factory is None:
            raise RuntimeError("a document store is required to replay a renumber")
        store = factory.for_account(record.account_id)
        moves = [
            ChapterRename(
                act=str(move.get("act") or ""),
                category=str(move.get("category") or "Chapter"),
                old_title=str(move["old_title"]),
                new_title=str(move["new_title"]),
            )
            for move in payload.get("moves") or []
        ]
        entries = [{"id": str(entry["id"]), "title": str(entry["title"])} for entry in payload.get("entries") or []]
        store.renumber_chapters(document_title, moves)
        self._chapter_repo.retitle(record.document_id, entries, record.account_id)

    def _store(self, owner: str) -> DocumentStore | None:
        """Return *owner*'s document store, or None when no store is configured."""
        if self._document_store_factory is None:
            return None
        return self._document_store_factory.for_account(owner)

    def _mentions_markup(self, document_id: str, owner: str) -> dict[str, str]:
        """Return paragraph ids mapped to the titles written as ``data-mentions``."""
        if self._mentions_repo is None:
            return {}
        return mentions_titles_by_paragraph(
            document_id,
            owner=owner,
            mentions_repo=self._mentions_repo,
            chapter_repo=self._mentions_chapter_repo,
        )

    def _names_markup(self, chapter_id: str, owner: str) -> dict[str, str]:
        """Return the chapter's name token ids mapped to the titles written as ``<span character>``."""
        if self._mentions_repo is None:
            return {}
        return dict(self._mentions_repo.token_names(owner, chapter_id=chapter_id))

    def _speakers_markup(self, chapter_id: str, owner: str) -> dict[str, SpeakerMark]:
        """Return the chapter's quoted token ids mapped to the speaker spans written around each quote."""
        return speaker_markup(chapter_id, owner=owner, sentence_repo=self._mentions_sentence_repo)

    def _refresh_mentions_markup(self, chapter_id: str, *, owner: str) -> None:
        """Refresh one chapter file's derived mention attributes."""
        store = self._store(owner)
        if store is None or self._nlp is None or self._document_repo is None or self._mentions_repo is None:
            return
        ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return
        document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        if document_id is None:
            return
        document = self._document_repo.load_shell(document_id, owner)
        if document is None:
            return
        with self._document_locks.shared(document_id), self._save_scope(chapter_id):
            write_mentions_markup(
                store,
                document,
                ch,
                self._nlp,
                mentions=self._mentions_markup(document_id, owner),
                names=self._names_markup(chapter_id, owner),
                speakers=self._speakers_markup(chapter_id, owner),
            )

    def _save_lock(self, chapter_id: str) -> threading.Lock:
        """Return the per-chapter save lock, registering *chapter_id* as in use.

        The caller must balance this with ``_save_release`` (use ``_save_scope``
        for a self-balancing context manager).
        """
        with self._save_registry_guard:
            lock = self._save_locks.get(chapter_id)
            if lock is None:
                lock = threading.Lock()
                self._save_locks[chapter_id] = lock
            self._save_users[chapter_id] = self._save_users.get(chapter_id, 0) + 1
            return lock

    def _save_release(self, chapter_id: str) -> None:
        """Release a ``_save_lock`` registration, evicting the entry when idle.

        The entry is dropped only once no holder and no waiter remain, so the
        registry does not grow per chapter id over a server's lifetime.
        """
        with self._save_registry_guard:
            users = self._save_users.get(chapter_id, 0) - 1
            if users <= 0:
                self._save_users.pop(chapter_id, None)
                self._save_locks.pop(chapter_id, None)
            else:
                self._save_users[chapter_id] = users

    @contextmanager
    def _save_scope(self, chapter_id: str) -> Iterator[None]:
        """Run one save/reconcile for *chapter_id* under its per-chapter lock.

        Saves to one chapter serialize (last-write-wins within the queue);
        distinct chapters proceed concurrently. Balances registration so the
        lock entry is evicted when idle.
        """
        lock = self._save_lock(chapter_id)
        try:
            with lock:
                yield
        finally:
            self._save_release(chapter_id)

    def list_by_document(self, document_id: str, *, owner: str) -> list[dict[str, object]]:
        """Return the editor's chapter list rows (ordered by index) for *owner*'s document.

        A document the caller does not own lists the same as one with no chapters:
        an empty list. Both mean the same thing to the caller — nothing here.
        Each row's ``spoken`` lists the characters chosen as the speaker of at
        least one of the chapter's quotes.
        """
        rows = self._chapter_repo.list_for_display(document_id, owner)
        spoken: dict[str, list[str]] = {}
        if self._mentions_sentence_repo is not None:
            spoken = spoken_by_chapter(self._mentions_sentence_repo.list_document_utterances(document_id, owner=owner))
        return [{**row, "spoken": spoken.get(str(row["id"]), [])} for row in rows]

    def word_frequency(self, document_id: str, *, owner: str) -> dict[str, Any] | None:
        """The document's most frequent names, words, and phrases, its close repeats, and the paragraphs each character is in.

        None when *owner* does not own the document.
        """
        sentences = self._chapter_repo.list_sentence_tokens(document_id, owner)
        if sentences is None:
            return None
        characters = self._chapter_repo.list_characters(document_id, owner)
        presence = self._character_presence(document_id, characters, owner=owner)
        return {**word_frequency_report(sentences, characters), "characters": [asdict(row) for row in presence]}

    def _character_presence(self, document_id: str, characters: Sequence[Chapter], *, owner: str) -> list[CharacterPresence]:
        if self._mentions_repo is None or self._mentions_sentence_repo is None:
            return []
        by_chapter = self._mentions_sentence_repo.list_document_utterances(document_id, owner=owner)
        return count_presence(
            characters,
            self._mentions_repo.document_mentions(document_id, owner),
            [utterance for utterances in by_chapter.values() for utterance in utterances],
            self._mentions_sentence_repo.manuscript_paragraph_utterances(document_id, owner=owner),
        )

    def chapters_with_words(self, document_id: str, words: str, *, owner: str) -> list[str] | None:
        """The ids of the manuscript chapters containing *words* (see ``word_match``); None when *words* is blank."""
        pattern = word_pattern(words)
        if pattern is None:
            return None
        return self._chapter_repo.find_chapters_matching(document_id, pattern, owner)

    def get(self, chapter_id: str, *, owner: str) -> Chapter | None:
        """Load a full chapter hierarchy, or None.

        None also covers a chapter of another account's document, so a chapter id
        belonging to someone else is no more confirmable than one never created.
        """
        return self._chapter_repo.load(chapter_id, owner)

    def open(self, chapter_id: str, *, owner: str) -> Chapter | None:
        """Load a chapter, materializing its owned markdown file when absent.

        When a store is configured, the chapter's owning document is resolved
        from the graph and, if ``chapter-{id}.md`` does not exist yet, the file
        is serialized from the graph and git-committed. Documents without a
        graph parent (orphans) are returned as-is.

        *owner* selects which account's store the file is written under, and the
        owning document is loaded scoped to that account, so a chapter belonging to
        someone else resolves to no document and nothing is written.
        """
        ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return None
        store = self._store(owner)
        if store is None or self._document_repo is None:
            return ch
        document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        if document_id is None:
            return ch
        document = self._document_repo.load_shell(document_id, owner)
        if document is None:
            return ch
        if not store.chapter_exists(document.title, ch.act, ch.title, ch.category):
            self._materialize_chapter(
                store, document, ch, mentions=self._mentions_markup(document_id, owner), names=self._names_markup(chapter_id, owner)
            )
        return ch

    def save_document(self, chapter_id: str, content: str, *, owner: str) -> ChapterSaveResult | None:
        """Save a chapter: write *content* to its owned file, rehydrate the graph, git-snap.

        The chapter's ``id``/``title`` (and its ``act``/``category`` when set) are forced
        into the file's front matter — the server, not the editor, owns identity. A
        manuscript chapter's ellipses are tidied. The returned ``content`` is the canonical
        span-form text and ``summary`` records what changed. Returns ``None`` for a missing
        chapter, a chapter *owner* does not own, an orphan, or when no store / nlp is
        configured (the endpoint reports 404).
        """
        store = self._store(owner)
        if store is None or self._nlp is None or self._document_repo is None:
            return None
        with measure("repo.chapter.load"):
            ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return None
        before_identity = _matching_identity(ch)
        with measure("repo.chapter.find_document_id"):
            document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        if document_id is None:
            return None
        with measure("repo.document.load"):
            document = self._document_repo.load_shell(document_id, owner)
        if document is None:
            return None
        mentions_by_paragraph = self._mentions_markup(document_id, owner)
        names_by_token = self._names_markup(chapter_id, owner)
        with self._document_locks.shared(document_id), self._save_scope(chapter_id):
            updates = {"id": chapter_id, "title": ch.title}
            if ch.act:
                updates["act"] = ch.act
            updates["category"] = ch.category
            with measure("stage.write_chapter"):
                store.write_chapter(
                    document.title,
                    ch.act,
                    ch.title,
                    front_matter.merge(content, updates),
                    ch.category,
                )
            with measure("stage.apply_chapter_file"):
                summary = apply_chapter_file(
                    document,
                    store.chapter_file(document.title, ch.act, ch.title, ch.category),
                    self._nlp,
                    self._chapter_repo,
                    self._uow_factory,
                    owner=owner,
                    preloaded=ch,
                    mentions=mentions_by_paragraph,
                    names=names_by_token,
                    tidy_text=None if ch.category == "Character" else tidy_ellipses,
                )
            if self._mentions_sentence_repo is not None:
                with measure("stage.speaker_marks"):
                    # The editor leaves the derived spans out of what it sends, so the file has none even where the text is unchanged.
                    write_back_chapter_file(
                        store.chapter_file(document.title, ch.act, ch.title, ch.category),
                        ch,
                        self._nlp,
                        mentions=mentions_by_paragraph,
                        names=names_by_token,
                        speakers=expected_speaker_marks(
                            ch,
                            document_id,
                            owner=owner,
                            chapter_repo=self._mentions_chapter_repo,
                            sentence_repo=self._mentions_sentence_repo,
                        ),
                    )
            with measure("stage.git_commit"):
                store.git_commit(document.title, f"save: chapter {chapter_id[:8]}")
        with measure("stage.trigger_mentions"):
            self._mark_mentions_outdated(ch, document_id, before_identity, owner)
            self._trigger_mentions(ch, document_id, before_identity, owner)
        with measure("stage.read_chapter"):
            canonical = store.read_chapter(document.title, ch.act, ch.title, ch.category)
        return ChapterSaveResult(content=canonical or "", summary=summary)

    def character_attributes(self, chapter_id: str, *, owner: str) -> CharacterAttributes | None:
        """Who the character is, or None when *owner* has no such Character chapter."""
        ch = self._chapter_repo.load(chapter_id, owner)
        return CharacterAttributes.of(ch) if ch is not None and ch.category == "Character" else None

    def save_character_attributes(self, chapter_id: str, attributes: CharacterAttributes, *, owner: str) -> ChapterSaveResult | None:
        """Replace who the character is, leaving the chapter's saved text as it is.

        It is saved as an edit of the file's front matter, so the graph, the
        file, git and the mentions follow as they do for a hand edit. Returns
        None when *owner* has no such Character chapter, or no store or nlp is
        configured.
        """
        if self.character_attributes(chapter_id, owner=owner) is None:
            return None
        content = self.open_document(chapter_id, owner=owner)
        if content is None:
            return None
        return self.save_document(chapter_id, replace_character_front_matter(content, attributes), owner=owner)

    def _mark_mentions_outdated(self, ch: Chapter, document_id: str, before: _MatchingIdentity, owner: str) -> None:
        """Send back the paragraphs a character's changed identity could affect.

        This happens during the save, because a later save can cancel the
        evaluation this one queues.
        """
        now = _matching_identity(ch)
        if self._mentions_repo is None or ch.category != "Character" or now == before:
            return
        mark_character_mentions_outdated(
            document_id,
            ch.id,
            [*before.names(), *now.names()],
            owner=owner,
            mentions_repo=self._mentions_repo,
            chapter_repo=self._mentions_chapter_repo,
        )

    def _trigger_mentions(
        self,
        ch: Chapter,
        document_id: str,
        before_identity: tuple[object, ...],
        owner: str,
    ) -> None:
        """Schedule the mention evaluation the save made necessary.

        A manuscript save schedules its own chapter, and a delayed structured
        attribution pass for it; a character save whose
        identity changed schedules one job for the whole document (the
        ambiguity of a shared name is decided by every character's name set),
        and a delayed model pass over the names that job leaves ambiguous;
        anything else schedules nothing. The scheduler coalesces jobs by the
        chapter that triggered them, so re-saving the same chapter cancels its
        superseded evaluation and queues the fresh state.
        """
        if self._mentions_repo is None:
            return
        identity_changed = ch.category == "Character" and _matching_identity(ch) != before_identity
        if ch.category == "Character" and not identity_changed:
            return
        if identity_changed:
            self._mentions_scheduler.schedule(ch.id, partial(self._document_mentions_job, document_id, owner=owner))
            self._attribution_scheduler.schedule(
                ch.id,
                partial(self._judge_changed_character, document_id, owner=owner),
                owner=owner,
                kind=DOCUMENT_JUDGE,
                document_id=document_id,
            )
        else:
            self._mentions_scheduler.schedule(
                ch.id,
                partial(
                    MentionsJob,
                    chapter_id=ch.id,
                    mentions_repo=self._mentions_repo,
                    chapter_repo=self._mentions_chapter_repo,
                    sentence_repo=self._mentions_sentence_repo,
                    owner=owner,
                    refresh_markup=partial(self._refresh_mentions_markup, owner=owner),
                    nlp=self._nlp,
                ),
            )
            self._schedule_attribution(ch.id, owner=owner)
            self._schedule_pov_analysis(ch.id, owner=owner)
            self._schedule_passage_index(ch.id, owner=owner)
            # It waits behind the attribution, which finds who speaks the new lines.
            self._schedule_voice_analysis(ch.id, owner=owner)

    def recheck_dialogue(self, document_id: str, *, owner: str) -> None:
        """Find the document's dialogue again in the background, after its kind of quote changed.

        The dialogue is outdated here as well as in the job, so that a chapter's
        next save still rechecks it if the server stops before the job runs.
        No model work is scheduled, because the writer did not ask for its cost.
        """
        if self._mentions_repo is None or self._mentions_sentence_repo is None:
            return
        self._mentions_sentence_repo.outdate_document_dialogue(document_id, owner=owner)
        self._mentions_scheduler.schedule(
            _DIALOGUE_RECHECK_KEY_PREFIX + document_id,
            partial(self._document_mentions_job, document_id, owner=owner, recheck_dialogue=True),
        )

    def _document_mentions_job(self, document_id: str, *, owner: str, recheck_dialogue: bool = False) -> DocumentMentionsJob:
        return DocumentMentionsJob(
            document_id=document_id,
            mentions_repo=self._mentions_repo,
            chapter_repo=self._mentions_chapter_repo,
            sentence_repo=self._mentions_sentence_repo,
            owner=owner,
            refresh_markup=partial(self._refresh_mentions_markup, owner=owner),
            nlp=self._nlp,
            recheck_dialogue=recheck_dialogue,
        )

    def _schedule_attribution(self, chapter_id: str, *, owner: str) -> None:
        """Schedule structured attribution for a saved manuscript chapter, to run after hours.

        Further saves of the chapter replace its entry, so a day's editing ends
        in one model call. It needs the
        sentence repository, because the pass reads utterances and writes their model speakers.
        """
        if self._mentions_repo is None or self._mentions_sentence_repo is None:
            return
        self._attribution_scheduler.schedule(
            chapter_id, partial(self._attribute_saved_chapter, chapter_id, owner=owner), owner=owner, kind=CHAPTER_ATTRIBUTION
        )

    def _schedule_analysis_retry(self, chapter_id: str, *, owner: str) -> None:
        """Schedule the rest of an analysis the writer asked for, to run after hours."""
        self._attribution_scheduler.schedule(
            _RETRY_WORK_KEY_PREFIX + chapter_id, self._chapter_attribution_job(chapter_id, owner=owner), owner=owner, kind=CHAPTER_RETRY
        )

    def _wants_nightly(self, setting: str, document_id: str | None, *, owner: str) -> bool:
        """Say whether *owner* has the document and has turned its *setting* on."""
        if self._document_repo is None or document_id is None:
            return False
        attrs = self._document_repo.load_attrs(document_id, owner)
        return attrs is not None and bool(attrs[setting])

    def _attribute_saved_chapter(self, chapter_id: str, *, owner: str) -> None:
        """Run structured attribution for a saved chapter, if its document asks for that after hours."""
        document_id = self._mentions_chapter_repo.find_document_id(chapter_id, owner)
        if self._wants_nightly("nightly_attribution", document_id, owner=owner):
            self._chapter_attribution_job(chapter_id, owner=owner)()

    def _judge_changed_character(self, document_id: str, *, owner: str) -> None:
        """Judge the names a changed character left ambiguous, if the document asks for that after hours."""
        if self._wants_nightly("nightly_attribution", document_id, owner=owner):
            self._document_judge_job(document_id, owner=owner)()

    def _schedule_pov_analysis(self, chapter_id: str, *, owner: str) -> None:
        """Schedule the point-of-view analysis of a saved manuscript chapter, to run after hours.

        Every save schedules it, because the document's setting is read when the job runs: turning the
        setting on covers the chapters already saved that day, and turning it off stops what waits.
        """
        if self._pov_analysis is not None:
            self._attribution_scheduler.schedule(
                _POV_WORK_KEY_PREFIX + chapter_id,
                partial(self._pov_analysis.analyse_saved_chapter, chapter_id, owner=owner),
                owner=owner,
                kind=CHAPTER_POV,
            )

    def index_every_chapter(self, document_id: str, *, owner: str) -> None:
        """Schedule every manuscript chapter to be indexed after hours, because a search of half a book misleads.

        A chapter that is already indexed costs nothing.
        """
        for chapter in self._chapter_repo.list_by_document(document_id, owner):
            if chapter["category"] != "Character":
                self._schedule_passage_index(str(chapter["id"]), owner=owner)

    def _schedule_passage_index(self, chapter_id: str, *, owner: str) -> None:
        """Schedule the chapter's index for search by meaning; as for the analysis, the job reads the setting."""
        if self._passage_indexer is not None:
            self._attribution_scheduler.schedule(
                _PASSAGES_WORK_KEY_PREFIX + chapter_id,
                partial(self._index_saved_chapter, chapter_id, owner=owner),
                owner=owner,
                kind=CHAPTER_PASSAGES,
            )

    def _index_saved_chapter(self, chapter_id: str, *, owner: str) -> None:
        """Index a chapter for search by meaning, if its document asks for that after hours."""
        document_id = self._mentions_chapter_repo.find_document_id(chapter_id, owner)
        if self._passage_indexer is not None and self._wants_nightly("nightly_passage_index", document_id, owner=owner):
            self._passage_indexer.index_chapter(chapter_id, owner=owner)

    def _schedule_voice_analysis(self, chapter_id: str, *, owner: str) -> None:
        """Schedule the scoring of the chapter's dialogue; as for the analysis, the job reads the setting."""
        if self._voice_analysis is not None:
            self._attribution_scheduler.schedule(
                _VOICES_WORK_KEY_PREFIX + chapter_id,
                partial(self._analyse_saved_chapter_voices, chapter_id, owner=owner),
                owner=owner,
                kind=CHAPTER_VOICES,
            )

    def _analyse_saved_chapter_voices(self, chapter_id: str, *, owner: str) -> None:
        """Score a chapter's new and changed lines, if its document asks for that after hours."""
        document_id = self._mentions_chapter_repo.find_document_id(chapter_id, owner)
        if (
            self._voice_analysis is not None
            and document_id is not None
            and self._wants_nightly("nightly_voice_analysis", document_id, owner=owner)
        ):
            self._voice_analysis.analyse_saved_chapter(document_id, chapter_id, owner=owner)

    def _chapter_attribution_job(self, chapter_id: str, *, owner: str) -> Callable[[], object]:
        return partial(
            evaluate_chapter_structured_attribution,
            chapter_id,
            owner=owner,
            mentions_repo=self._mentions_repo,
            chapter_repo=self._mentions_chapter_repo,
            sentence_repo=self._mentions_sentence_repo,
            refresh_markup=partial(self._refresh_mentions_markup, owner=owner),
        )

    def _document_judge_job(self, document_id: str, *, owner: str) -> Callable[[], object]:
        return partial(
            judge_document_mentions,
            document_id,
            owner=owner,
            mentions_repo=self._mentions_repo,
            chapter_repo=self._mentions_chapter_repo,
            refresh_markup=partial(self._refresh_mentions_markup, owner=owner),
            nlp=self._nlp,
        )

    def restore_pending_work(self, works: Iterable[PendingWork]) -> None:
        """Put the model work a previous run of the server left waiting back on the list.

        A row this server cannot rebuild is dropped, so it is not met again on every start.
        """
        if self._mentions_repo is None or self._mentions_sentence_repo is None:
            return
        for work in works:
            if work.kind == CHAPTER_ATTRIBUTION:
                self._attribution_scheduler.restore(work, partial(self._attribute_saved_chapter, work.key, owner=work.owner))
            elif work.kind == CHAPTER_RETRY:
                chapter_id = work.key.removeprefix(_RETRY_WORK_KEY_PREFIX)
                self._attribution_scheduler.restore(work, self._chapter_attribution_job(chapter_id, owner=work.owner))
            elif work.kind == DOCUMENT_JUDGE and work.document_id is not None:
                self._attribution_scheduler.restore(work, partial(self._judge_changed_character, work.document_id, owner=work.owner))
            elif work.kind == CHAPTER_POV and self._pov_analysis is not None:
                chapter_id = work.key.removeprefix(_POV_WORK_KEY_PREFIX)
                self._attribution_scheduler.restore(work, partial(self._pov_analysis.analyse_saved_chapter, chapter_id, owner=work.owner))
            elif work.kind == CHAPTER_PASSAGES and self._passage_indexer is not None:
                chapter_id = work.key.removeprefix(_PASSAGES_WORK_KEY_PREFIX)
                self._attribution_scheduler.restore(work, partial(self._index_saved_chapter, chapter_id, owner=work.owner))
            elif work.kind == CHAPTER_VOICES and self._voice_analysis is not None:
                chapter_id = work.key.removeprefix(_VOICES_WORK_KEY_PREFIX)
                self._attribution_scheduler.restore(work, partial(self._analyse_saved_chapter_voices, chapter_id, owner=work.owner))
            else:
                logger.warning("Dropping stored model work for %s: it cannot be rebuilt (kind %r)", work.key, work.kind)
                self._attribution_scheduler.discard(work.key)

    def analyse(self, chapter_id: str, *, owner: str) -> bool | None:
        """Judge every mention and speaker of a manuscript chapter afresh, and wait for the result.

        Answers whether the model judged every paragraph, or None when *owner*
        has no such chapter. A missing model key is refused before anything is
        forgotten. Raises ``TimeoutError`` when the result takes too long; the
        analysis then still finishes in the background.
        """
        chapter = self._chapter_repo.load(chapter_id, owner)
        if chapter is None:
            return None
        if chapter.category != "Chapter":
            raise ChapterCategoryMismatchError(chapter_id)
        if self._mentions_repo is None or self._mentions_sentence_repo is None:
            raise ChapterAnalysisUnavailableError("the mention passes are not configured")
        if not has_model_key():
            raise ChapterAnalysisUnavailableError("OPENAI_API_KEY is not set")
        analysis = ChapterAnalysis(
            chapter_id,
            owner=owner,
            mentions_repo=self._mentions_repo,
            chapter_repo=self._mentions_chapter_repo,
            sentence_repo=self._mentions_sentence_repo,
            nlp=self._nlp,
            refresh_markup=partial(self._refresh_mentions_markup, owner=owner),
            attribution_scheduler=self._attribution_scheduler,
            schedule_retry=partial(self._schedule_analysis_retry, chapter_id, owner=owner),
            retry_key=_RETRY_WORK_KEY_PREFIX + chapter_id,
        )
        self._mentions_scheduler.schedule(analysis.key, lambda: analysis)
        return analysis.outcome.result(timeout=_ANALYSIS_TIMEOUT_SECONDS)

    def open_document(self, chapter_id: str, *, owner: str, readonly: bool = False) -> str | None:
        """Read a chapter's owned file as canonical text, reconciling it first.

        Materializes ``chapter-{id}.md`` from the graph when it is missing,
        otherwise absorbs any hand edit through ``apply_chapter_file()``, then
        git-snaps and returns the canonical text. With ``readonly`` an existing
        file is returned as-is — no reconciliation, no git write — and only a
        missing file is materialised. Returns ``None`` for a missing chapter, a
        chapter *owner* does not own, an orphan, or when no store / nlp is
        configured (404).
        """
        store = self._store(owner)
        if store is None or self._nlp is None or self._document_repo is None:
            return None
        with measure("repo.chapter.load"):
            ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return None
        with measure("repo.chapter.find_document_id"):
            document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        if document_id is None:
            return None
        with measure("repo.document.load"):
            document = self._document_repo.load_shell(document_id, owner)
        if document is None:
            return None
        mentions_by_paragraph = self._mentions_markup(document_id, owner)
        names_by_token = self._names_markup(chapter_id, owner)
        speakers_by_token = self._speakers_markup(chapter_id, owner)
        with self._document_locks.shared(document_id), self._save_scope(chapter_id):
            if not store.chapter_exists(document.title, ch.act, ch.title, ch.category):
                with measure("stage.materialize"):
                    self._materialize_chapter(
                        store, document, ch, mentions=mentions_by_paragraph, names=names_by_token, speakers=speakers_by_token
                    )
            elif not readonly:
                with measure("stage.apply_chapter_file"):
                    apply_chapter_file(
                        document,
                        store.chapter_file(document.title, ch.act, ch.title, ch.category),
                        self._nlp,
                        self._chapter_repo,
                        self._uow_factory,
                        owner=owner,
                        preloaded=ch,
                        mentions=mentions_by_paragraph,
                        names=names_by_token,
                        speakers=speakers_by_token,
                    )
                with measure("stage.git_commit"):
                    store.git_commit(document.title, f"open: chapter {chapter_id[:8]}")
        with measure("stage.read_chapter"):
            return store.read_chapter(document.title, ch.act, ch.title, ch.category)

    def read_manuscript_files(
        self, document_id: str, choose: Callable[[Sequence[dict[str, object]]], Iterable[str]], *, owner: str
    ) -> ManuscriptFiles:
        """Read the files of the chapters *choose* picks from the document's rows, writing any that do not exist yet.

        The document's lock is taken once for all of them, because a waiting
        rename would block a second request for it and neither would finish.
        Raises DocumentNotFoundError, or UnreadableChapterError naming a chapter.
        """
        store = self._store(owner)
        if store is None or self._document_repo is None:
            raise RuntimeError("a document store is required to read chapter files")
        with self._document_locks.shared(document_id):
            document = self._document_repo.load_shell(document_id, owner)
            if document is None:
                raise DocumentNotFoundError(document_id)
            rows = self._chapter_repo.list_for_display(document_id, owner)
            chosen = set(choose(rows))
            markdown = {str(row["id"]): self._read_or_write_file(store, document, row, owner) for row in rows if row["id"] in chosen}
        return ManuscriptFiles(document, rows, markdown)

    def _read_or_write_file(self, store: DocumentStore, document: Document, row: dict[str, object], owner: str) -> str:
        """The content of one chapter's file; the caller holds the document's lock."""
        chapter_id, title = str(row["id"]), str(row["title"])
        place = (document.title, str(row["act"]), title, str(row["category"]))
        with self._save_scope(chapter_id):
            if not store.chapter_exists(*place):
                chapter = self._chapter_repo.load(chapter_id, owner)
                if chapter is None:
                    raise UnreadableChapterError(f"{title}: the chapter no longer exists")
                self._materialize_chapter(
                    store,
                    document,
                    chapter,
                    mentions=self._mentions_markup(document.id, owner),
                    names=self._names_markup(chapter_id, owner),
                    speakers=self._speakers_markup(chapter_id, owner),
                )
            try:
                content = store.read_chapter(*place)
            except (OSError, UnicodeDecodeError) as exc:
                raise UnreadableChapterError(f"{title}: its file cannot be read") from exc
        if content is None:
            raise UnreadableChapterError(f"{title}: its file is missing")
        return content

    def _materialize_chapter(  # pylint: disable=too-many-arguments
        self,
        store: DocumentStore,
        document: Document,
        ch: Chapter,
        *,
        mentions: dict[str, str] | None = None,
        names: dict[str, str] | None = None,
        speakers: dict[str, SpeakerMark] | None = None,
    ) -> None:
        """Write the chapter's owned markdown file from the graph and git-commit it."""
        content = markdown_writer.render_chapter_markdown(ch, self._nlp, mentions=mentions, names=names, speakers=speakers)
        store.write_chapter(document.title, ch.act, ch.title, content, ch.category)
        store.git_commit(document.title, f"materialize: chapter {ch.id[:8]}")

    def create(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
        self,
        chapter_id: str,
        title: str,
        document_id: str,
        after_chapter_id: str | None = None,
        category: Literal["Chapter", "Character"] = "Chapter",
        *,
        owner: str,
        first_name: str = "",
        surname: str = "",
        age: int | None = None,
        location: str = "",
        gender: Gender | None = None,
    ) -> Chapter:
        """Create a new empty chapter, placed after *after_chapter_id*, and commit it.

        ``after_chapter_id=None`` places the chapter first (index 0). The new
        chapter takes the act of the chapter it follows, or when first, of the
        chapter it precedes, so that it lands in the act the writer added it to;
        a neighbour of the other category lends no act. The character details
        are kept on the chapter and written to its front matter. The empty
        ``chapter-{id}.md`` (front matter only) is written when a document store
        is configured. *owner* must own *document_id*: a create against a document
        belonging to someone else raises ``DocumentNotFoundError`` rather than
        attaching a chapter to it.
        """
        if self._document_repo is None or self._document_repo.load_shell(document_id, owner) is None:
            raise DocumentNotFoundError(document_id)
        index = self._resolve_index(document_id, after_chapter_id, owner)
        for row in self._chapter_repo.list_by_document(document_id, owner):
            if str(row.get("title") or "").lower() == title.lower():
                raise DuplicateTitleError(title)
        document_repo = self._document_repo
        if document_repo is None or document_repo.load_shell(document_id, owner) is None:
            raise DocumentNotFoundError(document_id)
        ch = Chapter(
            id=chapter_id,
            title=title,
            act=self._neighbour_act(document_id, index, category, owner),
            category=category,
            first_name=first_name,
            surname=surname,
            age=age,
            location=location,
            gender=gender,
            state=DataState.NEW,
        )
        uow = self._uow_factory.get_unit_of_work()
        uow.register(ch, document_id=document_id, index=str(index), owner=owner)
        uow.commit()
        store = self._store(owner)
        if store is not None and self._document_repo is not None:
            document = self._document_repo.load_shell(document_id, owner)
            if document is not None:
                self._materialize_new_chapter(store, document, ch)
        return ch

    def _neighbour_act(self, document_id: str, index: int, category: str, owner: str) -> str:
        """The act of the chapter a new chapter at *index* follows, or of the one it precedes when first."""
        rows = self._chapter_repo.list_by_document(document_id, owner)
        wanted = index - 1 if index > 0 else 0
        neighbour = next((row for row in rows if int(row["index"]) == wanted), None)
        if neighbour is None or str(neighbour.get("category") or "Chapter") != category:
            return ""
        return str(neighbour.get("act") or "")

    def _resolve_index(self, document_id: str, after_chapter_id: str | None, owner: str) -> int:
        """Return the index of a new chapter placed after *after_chapter_id*."""
        if after_chapter_id is None:
            return 0
        for row in self._chapter_repo.list_by_document(document_id, owner):
            if row["id"] == after_chapter_id:
                return int(row["index"]) + 1
        raise ChapterAfterNotFoundError(after_chapter_id)

    def _materialize_new_chapter(self, store: DocumentStore, document: Document, ch: Chapter) -> None:
        """Write the new chapter's empty owned markdown file and git-commit it."""
        content = markdown_writer.render_chapter_markdown(ch, self._nlp)
        store.write_chapter(document.title, ch.act, ch.title, content, ch.category)
        store.git_commit(document.title, f"create: chapter {ch.id[:8]}")

    def move(self, chapter_id: str, after_chapter_id: str | None, *, owner: str) -> Chapter | None:
        """Move *chapter_id* to follow *after_chapter_id*, or first when None.

        Returns None when the chapter does not exist or is orphaned, raises
        ``ChapterAfterNotFoundError`` when *after_chapter_id* is not a chapter
        of the same document.  Moving a chapter after itself is a no-op.

        The moved chapter adopts its neighbour's ``act`` (the server owns it):
        the act of the chapter it is placed after, or — when moved first — the
        act of the chapter it is placed before (the document's old first
        chapter). A move after the chapter it already follows still adopts
        that chapter's act, because that is how a chapter at the start of an
        act joins the act before it. The adoption is skipped when the
        neighbour is a different category (a move to the front of the mover's
        own block). A move that would land outside
        the mover's category — including moving first ahead of the other
        category — raises ``ChapterCategoryMismatchError`` and changes nothing.
        """
        ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return None
        if chapter_id == after_chapter_id:
            return ch
        document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        if document_id is None:
            return None
        members = self._chapter_repo.list_by_document(document_id, owner)
        if after_chapter_id is not None and after_chapter_id not in {row["id"] for row in members}:
            raise ChapterAfterNotFoundError(after_chapter_id)
        if _crosses_category(members, ch, after_chapter_id):
            raise ChapterCategoryMismatchError(chapter_id)
        ordered_ids = [str(row["id"]) for row in members]
        ordered_ids.remove(chapter_id)
        if after_chapter_id is None:
            ordered_ids.insert(0, chapter_id)
        else:
            ordered_ids.insert(ordered_ids.index(after_chapter_id) + 1, chapter_id)
        neighbor = members[0] if after_chapter_id is None else next(row for row in members if row["id"] == after_chapter_id)
        if _row_category(neighbor) == (ch.category or "Chapter"):
            adopted_act = str(neighbor.get("act") or "")
            if ch.act != adopted_act:
                ch.act = adopted_act
                ch.state = DataState.CHANGED
                uow = self._uow_factory.get_unit_of_work()
                uow.register(ch, document_id=document_id, owner=owner)
                uow.commit()
        self._chapter_repo.reorder(document_id, ordered_ids, owner=owner)
        return ch

    def match_character(self, document_id: str, name: str, *, owner: str) -> dict[str, str] | None:
        """Return the Character chapter *name* names in *document_id*, the way a POV name matches.

        Only a full match counts: unlike :meth:`set_pov` there is no suggestion for a
        partial name, because the chapter list filter resets on anything that is not a match.
        """
        if not name.strip():
            return None
        return self._chapter_repo.find_character_by_name(document_id, name_words(name), owner)

    def set_pov(self, chapter_id: str, name: str, *, owner: str) -> dict[str, object] | None:
        """Set, suggest, or clear the chapter's point-of-view character.

        The matching and persistence live in :mod:`dockb.services.chapter_front_matter`."""
        ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return None
        document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        if document_id is None:
            return None
        document = self._document_repo.load_shell(document_id, owner) if self._document_repo is not None else None
        return apply_set_pov(
            ch,
            document_id,
            name,
            chapter_repo=self._chapter_repo,
            uow_factory=self._uow_factory,
            store=self._store(owner),
            document=document,
            owner=owner,
        )

    def renumber(self, document_id: str, *, owner: str, start: int = 1) -> list[dict[str, str]] | None:
        """Renumber every act chapter of *document_id*, from *start*, in display order.

        Chapters of category ``Chapter`` take their position in the document's
        chapter order (what the editor lists, ``PART_OF.index``) as their new
        number — counting from *start* (1 by default, 0 when the writer counts
        from zero): the number in the title is rewritten in place, any letter
        suffix goes, and a title with no number gains one at the end (see
        :mod:`dockb.chapter_numbers`). ``Character`` chapters are untouched — they
        carry no number — but their titles still count when the new titles are
        checked for duplicates, so a renumber cannot quietly walk over one. The
        whole renumber is planned before anything is written: a case-insensitive
        duplicate raises ``DuplicateTitleError`` and nothing changes. The graph titles
        are rewritten (one transaction) and the markdown files move through the store's
        own git commit; a document with no store still has its graph retitled. With both
        a graph and a store the renumber is journaled first, so a crash between the two
        leaves a record the next boot replays. The whole renumber holds the document's
        exclusive lock.

        Returns one ``{id, old_title, new_title}`` per chapter whose title
        changed, ``[]`` when nothing needed changing, and ``None`` when *owner*
        does not own such a document.
        """
        document = self._document_repo.load_shell(document_id, owner) if self._document_repo is not None else None
        if document is None:
            return None
        with self._document_locks.exclusive(document_id):
            entries, renames, moves = plan_renumber(self._chapter_repo.list_by_document(document_id, owner), start=start)
            if not entries:
                return []
            store = self._store(owner)
            if store is None:
                self._chapter_repo.retitle(document_id, entries, owner)
                return renames
            record = JournalRecord.new(
                "chapter-renumber",
                account_id=owner,
                document_id=document_id,
                payload={
                    "document_title": document.title,
                    "entries": entries,
                    "moves": [
                        {"act": move.act, "category": move.category, "old_title": move.old_title, "new_title": move.new_title}
                        for move in moves
                    ],
                },
            )
            store.journal().write(record)
            store.renumber_chapters(document.title, moves)
            self._chapter_repo.retitle(document_id, entries, owner)
            store.journal().remove(record.op_id)
            return renames

    def update(
        self,
        chapter_id: str,
        title: str,
        *,
        owner: str,
    ) -> Chapter | None:
        """Update the chapter title, renaming its owned file and refreshing the graph.

        Returns None if not found. A title change with a document store is journaled
        before anything moves: the record names the old and new titles, so a crash
        between the git mv and the graph commit is repaired at the next boot. The
        whole update holds the document's exclusive lock, so a rename never interleaves
        with a save of one of its sibling chapters.
        """
        ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return None
        document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        with self._document_locks.exclusive(document_id or chapter_id):
            if document_id is not None:
                for row in self._chapter_repo.list_by_document(document_id, owner):
                    if row["id"] != chapter_id and str(row.get("title") or "").lower() == title.lower():
                        raise DuplicateTitleError(title)
            old_title = ch.title
            ch.title = title
            ch.state = DataState.CHANGED
            uow = self._uow_factory.get_unit_of_work()
            uow.register(ch, document_id=document_id or "", owner=owner)
            store = self._store(owner)
            if store is None or title == old_title or document_id is None or self._document_repo is None:
                uow.commit()
                return ch
            store_document = self._document_repo.load_shell(document_id, owner)
            if store_document is None:
                uow.commit()
                return ch
            record = JournalRecord.new(
                "chapter-rename",
                account_id=owner,
                document_id=document_id,
                payload={
                    "chapter_id": chapter_id,
                    "document_title": store_document.title,
                    "act": ch.act or "",
                    "category": ch.category or "Chapter",
                    "from": old_title,
                    "to": title,
                },
            )
            store.journal().write(record)
            store.rename_chapter(store_document.title, ch.act, old_title, title, ch.category)
            uow.commit()
            store.journal().remove(record.op_id)
        return ch

    def delete(self, chapter_id: str, *, owner: str) -> bool:
        """Delete a chapter: remove its owned store file, then the graph subtree.

        The markdown file (``git rm`` + commit) goes first so a failure leaves
        the graph intact for a retry. The graph DELETED write cascades to the
        chapter's paragraphs, sentences, and tokens. Returns False if not found.
        The whole delete holds the document's exclusive lock.
        """
        ch = self._chapter_repo.load(chapter_id, owner)
        if ch is None:
            return False
        document_id = self._chapter_repo.find_document_id(chapter_id, owner)
        with self._document_locks.exclusive(document_id or chapter_id):
            store = self._store(owner)
            if store is not None and self._document_repo is not None and document_id is not None:
                document = self._document_repo.load_shell(document_id, owner)
                if document is not None:
                    store.remove_chapter(document.title, ch.act, ch.title, ch.category)
            ch.state = DataState.DELETED
            uow = self._uow_factory.get_unit_of_work()
            uow.register(ch, document_id=document_id or "", owner=owner)
            uow.commit()
        _forget_pov_records(self._pov_analyses, [chapter_id])
        return True


# ---------------------------------------------------------------------------
# Paragraph Service
# ---------------------------------------------------------------------------


class ParagraphService:
    """CRUD operations for Paragraph entities."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        paragraph_repo: ParagraphRepository,
        session_context: SessionContext | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._paragraph_repo = paragraph_repo
        self._session_context = session_context

    def list_by_chapter(self, chapter_id: str, *, owner: str) -> list[dict[str, str]]:
        """Return paragraph summaries for a chapter.

        A chapter the caller does not own lists the same as one with no paragraphs:
        an empty list.
        """
        return self._paragraph_repo.list_by_chapter(chapter_id, owner)

    def get(self, paragraph_id: str, *, owner: str) -> Paragraph | None:
        """Load a full paragraph hierarchy, or None.

        None also covers a paragraph of another account's document, so a paragraph id
        belonging to someone else is no more confirmable than one never created.
        """
        return self._paragraph_repo.load(paragraph_id, owner)

    def create(  # pylint: disable=too-many-arguments
        self,
        paragraph_id: str,
        content: list[Sentence],
        chapter_id: str,
        *,
        owner: str,
        layout_kind: LayoutKind = "normal",
        layout_variant: LayoutVariant = "",
    ) -> Paragraph:
        """Create a new paragraph with content and commit it.

        The paragraph is written through its chapter, so the chapter has to be the
        caller's: a write whose ``MATCH`` matches nothing writes nothing and reports no
        error, which would answer 200 for a paragraph that does not exist. Raises
        ``ChapterNotFoundError`` instead, which the route reports as 404.
        """
        if not self._paragraph_repo.owns_chapter(chapter_id, owner):
            raise ChapterNotFoundError(chapter_id)
        para = Paragraph(
            id=paragraph_id,
            state=DataState.NEW,
            layout_kind=layout_kind,
            layout_variant=layout_variant,
        )
        for sent in content:
            para.append_child(sent)

        if self._can_use_async():
            self._enqueue_content_jobs(para, chapter_id=chapter_id, owner=owner)
        else:
            uow = self._uow_factory.get_unit_of_work()
            uow.register(para, chapter_id=chapter_id, owner=owner)
            uow.commit()
        return para

    def update(  # pylint: disable=too-many-arguments
        self,
        paragraph_id: str,
        content: list[Sentence],
        chapter_id: str | None = None,
        *,
        owner: str,
        layout_kind: LayoutKind = "normal",
        layout_variant: LayoutVariant = "",
    ) -> Paragraph | None:
        """Replace paragraph content.  Handles sentence gain/loss.

        Returns None if the paragraph is not there for *owner* — which is also what a
        paragraph of another account's document returns.
        """
        para = self._paragraph_repo.load(paragraph_id, owner)
        if para is None:
            return None
        validate_layout(layout_kind, layout_variant)
        para.layout_kind = layout_kind
        para.layout_variant = layout_variant

        existing_ids = {s.id for s in para.sentences}
        new_ids = {s.id for s in content}

        for sid in existing_ids - new_ids:
            para.delete_child(sid)

        for sent in content:
            if sent.id not in existing_ids:
                para.append_child(sent)

        para.state = DataState.CHANGED

        if self._can_use_async():
            self._enqueue_content_jobs(para, chapter_id=chapter_id or "", owner=owner)
        else:
            uow = self._uow_factory.get_unit_of_work()
            uow.register(para, chapter_id=chapter_id or "", owner=owner)
            uow.commit()
        return para

    def delete(self, paragraph_id: str, *, owner: str) -> bool:
        """Delete a paragraph and all children.

        Returns False if the paragraph is not there for *owner*, which is also what a
        paragraph of another account's document returns.
        """
        para = self._paragraph_repo.load(paragraph_id, owner)
        if para is None:
            return False
        para.state = DataState.DELETED
        uow = self._uow_factory.get_unit_of_work()
        uow.register(para, chapter_id="", owner=owner)
        uow.commit()
        return True

    def _can_use_async(self) -> bool:
        """Return True if a session context with job queue is available."""
        return (
            self._session_context is not None
            and self._session_context.job_queue is not None
            and self._session_context.doc_cache is not None
        )

    def _enqueue_content_jobs(self, para: Paragraph, **parent_ids: str) -> None:
        """Enqueue DeleteJob + ReconstructJob + CommitJob for content changes."""
        assert self._session_context is not None
        jq = self._session_context.job_queue
        dc = self._session_context.doc_cache

        reconstructor = AsyncReconstructor(doc_cache=dc, queue=jq)  # type: ignore[arg-type]
        reconstructor.run(para)

        commit_job = CommitJob(self._uow_factory)
        commit_job.add(para, **parent_ids)
        jq.enqueue(commit_job)  # type: ignore[union-attr]


# ---------------------------------------------------------------------------
# Sentence Service
# ---------------------------------------------------------------------------


class SentenceService:
    """CRUD operations for Sentence entities."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        sentence_repo: SentenceRepository,
        session_context: SessionContext | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._sentence_repo = sentence_repo
        self._session_context = session_context

    def list_by_paragraph(self, paragraph_id: str, *, owner: str) -> list[dict[str, str]]:
        """Return sentence summaries for a paragraph.

        A paragraph the caller does not own lists the same as one with no sentences:
        an empty list.
        """
        return self._sentence_repo.list_by_paragraph(paragraph_id, owner)

    def get(self, sentence_id: str, *, owner: str) -> Sentence | None:
        """Load a full sentence with tokens, or None.

        None also covers a sentence of another account's document, so a sentence id
        belonging to someone else is no more confirmable than one never created.
        """
        return self._sentence_repo.load(sentence_id, owner)

    def create(  # pylint: disable=too-many-arguments
        self,
        sentence_id: str,
        text: str,
        paragraph_id: str,
        *,
        owner: str,
        format_runs: Sequence[FormatRun] = (),
    ) -> Sentence:
        """Create a new sentence with text and commit it.

        The sentence is written through its paragraph, so the paragraph has to be the
        caller's: a write whose ``MATCH`` matches nothing writes nothing and reports no
        error, which would answer 200 for a sentence that does not exist. Raises
        ``ParagraphNotFoundError`` instead, which the route reports as 404.

        The text is set on the sentence (marking it dirty).  Tokenisation
        happens asynchronously via the job queue when a session context is
        available, or synchronously via UoW commit otherwise.
        """
        if not self._sentence_repo.owns_paragraph(paragraph_id, owner):
            raise ParagraphNotFoundError(paragraph_id)
        sent = Sentence(id=sentence_id)
        sent.set_text(text)
        sent.format_runs = list(format_runs)

        if self._can_use_async():
            self._enqueue_content_jobs(sent, paragraph_id=paragraph_id, owner=owner)
        else:
            uow = self._uow_factory.get_unit_of_work()
            uow.register(sent, paragraph_id=paragraph_id, owner=owner)
            uow.flush_pending()
        return sent

    def update(  # pylint: disable=too-many-arguments
        self,
        sentence_id: str,
        text: str,
        paragraph_id: str | None = None,
        *,
        owner: str,
        format_runs: Sequence[FormatRun] = (),
    ) -> Sentence | None:
        """Replace sentence text.

        Returns None if the sentence is not there for *owner* — which is also what a
        sentence of another account's document returns.
        """
        sent = self._sentence_repo.load(sentence_id, owner)
        if sent is None:
            return None

        sent.set_text(text)
        sent.format_runs = list(format_runs)

        if self._can_use_async():
            self._enqueue_content_jobs(sent, paragraph_id=paragraph_id or "", owner=owner)
        else:
            uow = self._uow_factory.get_unit_of_work()
            uow.register(sent, paragraph_id=paragraph_id or "", owner=owner)
            uow.flush_pending()
        return sent

    def delete(self, sentence_id: str, *, owner: str) -> bool:
        """Delete a sentence and all tokens.

        Returns False if the sentence is not there for *owner*, which is also what a
        sentence of another account's document returns.
        """
        sent = self._sentence_repo.load(sentence_id, owner)
        if sent is None:
            return False
        sent.state = DataState.DELETED
        uow = self._uow_factory.get_unit_of_work()
        uow.register(sent, paragraph_id="", owner=owner)
        uow.commit()
        return True

    def _can_use_async(self) -> bool:
        """Return True if a session context with job queue is available."""
        return (
            self._session_context is not None
            and self._session_context.job_queue is not None
            and self._session_context.doc_cache is not None
        )

    def _enqueue_content_jobs(self, sent: Sentence, **parent_ids: str) -> None:
        """Enqueue DeleteJob + ReconstructJob + CommitJob for content changes."""
        assert self._session_context is not None
        jq = self._session_context.job_queue
        dc = self._session_context.doc_cache

        reconstructor = AsyncReconstructor(doc_cache=dc, queue=jq)  # type: ignore[arg-type]
        reconstructor.run(sent)

        commit_job = CommitJob(self._uow_factory)
        commit_job.add(sent, **parent_ids)
        jq.enqueue(commit_job)  # type: ignore[union-attr]
