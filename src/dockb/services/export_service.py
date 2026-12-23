"""Builds exported files, and previews of templates, from a document's saved chapters."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, fields, replace
from typing import TYPE_CHECKING

from dockb.exceptions import DocumentNotFoundError, ExportRefusedError
from dockb.export.chapter_headings import heading_lines, number_chapters
from dockb.export.contact import ContactDetails
from dockb.export.file_name import export_file_name
from dockb.export.plan import BookDetails, ExportPlan, PlannedChapter, TitlePage, plan_export, plan_title_page
from dockb.export.template_settings import TemplateSettings
from dockb.export.word_writer import WordProperties, write_word

if TYPE_CHECKING:
    from dockb.models.document import Document
    from dockb.repositories.chapter_repository import ChapterRepository
    from dockb.repositories.document_repository import DocumentRepository
    from dockb.services.crud_services import ChapterService
    from dockb.services.export_templates import ExportTemplateService

_Row = Mapping[str, object]

_CONTACT_PLACEHOLDERS = ContactDetails(legal_name="Legal name", address="Address", email="Email", phone="Phone")


@dataclass(frozen=True)
class ChapterHeading:
    """The lines that head one chapter with some template."""

    chapter_id: str
    lines: list[str]


@dataclass(frozen=True)
class ExportedFile:
    """A finished file and the name to save it under."""

    name: str
    content: bytes


class ExportService:
    """Exports a document, or some of its chapters, for the account that owns it."""

    def __init__(
        self,
        templates: ExportTemplateService,
        document_repo: DocumentRepository,
        chapter_repo: ChapterRepository,
        chapter_service: ChapterService,
    ) -> None:
        self._templates = templates
        self._document_repo = document_repo
        self._chapter_repo = chapter_repo
        self._chapter_service = chapter_service

    def headings(self, document_id: str, template_id: str, *, owner: str) -> list[ChapterHeading]:
        """The heading each chapter that can be exported gets with the template, in document order."""
        settings = self._templates.get(template_id, owner=owner).settings
        self._load_document(document_id, owner)
        return _headings(self._chapter_repo.list_by_document(document_id, owner), settings)

    def export(self, document_id: str, template_id: str, chapter_ids: Collection[str] | None, *, owner: str) -> ExportedFile:
        """The file of the chosen chapters, or of the whole document when *chapter_ids* is None."""
        settings = self._templates.get(template_id, owner=owner).settings
        contact = self._templates.get_contact(owner=owner)
        book, plan, headings = self._plan(document_id, settings, chapter_ids, contact, owner)
        chosen = None if chapter_ids is None else [heading.lines for heading in headings if heading.chapter_id in chapter_ids]
        return ExportedFile(export_file_name(book.title, chosen, "docx"), _word_file(book, plan))

    def preview_chapter(self, document_id: str, settings: TemplateSettings, chapter_id: str, *, owner: str) -> bytes:
        """The file of one chapter in the look of *settings*, which need not be saved."""
        book, plan, _ = self._plan(document_id, settings, [chapter_id], ContactDetails(), owner)
        return _word_file(book, plan)

    def preview_title_page(self, document_id: str, settings: TemplateSettings, *, owner: str) -> bytes:
        """A file of the title page alone, with a placeholder for each empty contact detail."""
        document = self._load_document(document_id, owner)
        rows = self._chapter_repo.list_for_display(document_id, owner)
        contact = self._templates.get_contact(owner=owner)
        missing = {
            field.name: getattr(_CONTACT_PLACEHOLDERS, field.name) for field in fields(contact) if not getattr(contact, field.name).strip()
        }
        book = self._book(document, rows, owner)
        page = _title_page(book, rows, replace(contact, **missing), settings)
        if page is None:
            raise ExportRefusedError("the template has no title page")
        return _word_file(book, plan_export(book, [], settings, title_page=page))

    def _load_document(self, document_id: str, owner: str) -> Document:
        document = self._document_repo.load_shell(document_id, owner)
        if document is None:
            raise DocumentNotFoundError(document_id)
        return document

    def _plan(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, document_id: str, settings: TemplateSettings, chapter_ids: Collection[str] | None, contact: ContactDetails, owner: str
    ) -> tuple[BookDetails, ExportPlan, list[ChapterHeading]]:
        files = self._chapter_service.read_manuscript_files(document_id, lambda rows: _chosen(rows, chapter_ids), owner=owner)
        manuscript = _manuscript_rows(files.rows)
        numbers = number_chapters([str(row["title"]) for row in manuscript])
        chapters = [
            PlannedChapter(str(row["title"]), number, files.markdown[str(row["id"])])
            for row, number in zip(manuscript, numbers, strict=True)
            if row["id"] in files.markdown
        ]
        book = self._book(files.document, files.rows, owner)
        page = _title_page(book, files.rows, contact, settings) if chapter_ids is None else None
        plan = plan_export(book, chapters, settings, title_page=page)
        return book, plan, _headings(files.rows, settings)

    def _book(self, document: Document, rows: Sequence[_Row], owner: str) -> BookDetails:
        return BookDetails(
            title=document.title,
            byline=self._templates.byline(document.author, owner=owner),
            header_name=document.header_name,
            dialogue_quotes=document.dialogue_quotes,
            characters=[str(row["title"]) for row in rows if row["category"] == "Character"],
        )


def _manuscript_rows(rows: Sequence[_Row]) -> list[_Row]:
    return [row for row in rows if row["category"] != "Character"]


def _chosen(rows: Sequence[_Row], chapter_ids: Collection[str] | None) -> list[str]:
    """The ids of the chapters to export; raises ExportRefusedError when they cannot all be."""
    exportable = [str(row["id"]) for row in _manuscript_rows(rows)]
    if not exportable:
        raise ExportRefusedError("the document has no chapters to export")
    if chapter_ids is None:
        return exportable
    if not chapter_ids:
        raise ExportRefusedError("no chapters were chosen")
    if not set(chapter_ids) <= set(exportable):
        raise ExportRefusedError("a chosen chapter is a character or is not in this document")
    return list(chapter_ids)


def _headings(rows: Sequence[_Row], settings: TemplateSettings) -> list[ChapterHeading]:
    manuscript = _manuscript_rows(rows)
    titles = [str(row["title"]) for row in manuscript]
    return [
        ChapterHeading(str(row["id"]), heading_lines(title, number, settings.chapter_heading))
        for row, title, number in zip(manuscript, titles, number_chapters(titles), strict=True)
    ]


def _title_page(book: BookDetails, rows: Sequence[_Row], contact: ContactDetails, settings: TemplateSettings) -> TitlePage | None:
    word_count = sum(int(str(row["word_count"])) for row in _manuscript_rows(rows))
    return plan_title_page(book, contact, word_count, settings)


def _word_file(book: BookDetails, plan: ExportPlan) -> bytes:
    return write_word(plan, WordProperties(title=book.title, author=book.byline))
