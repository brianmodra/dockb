"""Tests for the export routes, over the real services, account database and chapter files."""

from __future__ import annotations

import io
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import unquote

import pytest
import spacy
from docx import Document as open_word
from fastapi.testclient import TestClient

from dockb.app_factory import create_app
from dockb.controllers.auth import get_current_user, get_owner
from dockb.controllers.exports import set_export_service, set_export_template_service
from dockb.infrastructure.accounts.store import AccountStore
from dockb.infrastructure.document_store import DocumentStoreFactory
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.services.crud_services import ChapterService
from dockb.services.document_locks import DocumentLocks
from dockb.services.export_service import ExportService
from dockb.services.export_templates import ExportTemplateService

_CONTACT = {"legal_name": "Ann Berg", "address": "1 Road\nTown", "email": "ann@example.com", "phone": "555"}
_CHAPTERS = [
    ("c0", "Prologue 0", "Chapter", 100),
    ("c1", "Opening 1", "Chapter", 1400),
    ("c2", "Setup 8", "Chapter", 1500),
    ("m1", "Mary", "Character", 9000),
]


class _DocumentRepo:  # pylint: disable=too-few-public-methods
    def __init__(self, documents: dict[str, Document]) -> None:
        self.documents = documents

    def load_shell(self, document_id: str, owner: str) -> Document | None:
        document = self.documents.get(document_id)
        return document if document is not None and document.owner == owner else None


class _ChapterRepo:
    def __init__(self, rows: dict[str, list[dict[str, Any]]]) -> None:
        self.rows = rows

    def list_for_display(self, document_id: str, owner: str) -> list[dict[str, Any]]:  # pylint: disable=unused-argument
        return self.rows.get(document_id, [])

    def list_by_document(self, document_id: str, owner: str) -> list[dict[str, Any]]:
        return [{key: value for key, value in row.items() if key != "word_count"} for row in self.list_for_display(document_id, owner)]

    def load(self, chapter_id: str, owner: str) -> Chapter | None:  # pylint: disable=unused-argument
        sentence = Sentence()
        sentence.set_text("From the graph.")
        paragraph = Paragraph(id="p1")
        paragraph.sentences.append(sentence)
        [title] = [row["title"] for rows in self.rows.values() for row in rows if row["id"] == chapter_id]
        chapter = Chapter(id=chapter_id, title=title)
        chapter.paragraphs.append(paragraph)
        return chapter


class _CountingLocks(DocumentLocks):
    def __init__(self) -> None:
        super().__init__()
        self.shared_calls: list[str] = []

    @contextmanager
    def shared(self, document_id: str) -> Iterator[None]:
        self.shared_calls.append(document_id)
        with super().shared(document_id):
            yield


class _World:  # pylint: disable=too-few-public-methods,too-many-instance-attributes
    """Two accounts, a book of abby's with files on disk, and a client signed in as abby."""

    def __init__(self, tmp_path: Any) -> None:
        self.accounts = AccountStore(base_dir=tmp_path / "accounts", secret="s")
        for name in ("abby", "bob"):
            self.accounts.create_user(name, email=None, display_name=name)
        self.abby, self.bob = (str((self.accounts.get_user(name) or {})["id"]) for name in ("abby", "bob"))
        self.owner = self.abby
        rows = [
            {"id": id_, "title": title, "act": "", "category": category, "word_count": words} for id_, title, category, words in _CHAPTERS
        ]
        self.documents = {
            "d1": Document(id="d1", title="Linchpin", author="Ann van der Berg", owner=self.abby),
            "d2": Document(id="d2", title="Other", author="Bob", owner=self.bob),
            "empty": Document(id="empty", title="Empty", author="Ann", owner=self.abby),
        }
        self.chapters = _ChapterRepo({"d1": rows, "empty": [rows[3]]})
        self.locks = _CountingLocks()
        stores = DocumentStoreFactory(base_dir=tmp_path / "files")
        self.files = stores.for_account(self.abby)
        for row in rows:
            body = f"“Hello,” said {row['id']}."
            self.files.write_chapter("Linchpin", "", row["title"], f"---\nid: {row['id']}\n---\n\n{body}\n", row["category"])
        document_repo: Any = _DocumentRepo(self.documents)
        chapter_repo: Any = self.chapters
        uow_factory: Any = None
        chapter_service = ChapterService(
            uow_factory,
            chapter_repo,
            document_repo,
            stores,
            nlp=spacy.blank("en"),
            document_locks=self.locks,
        )
        templates = ExportTemplateService(self.accounts, document_repo)
        set_export_template_service(templates)
        set_export_service(ExportService(templates, document_repo, chapter_repo, chapter_service))
        app = create_app()
        app.dependency_overrides[get_owner] = lambda: self.owner
        app.dependency_overrides[get_current_user] = lambda: "abby"
        self.client = TestClient(app)

    def add_template(self, name: str = "Penguin", **settings: Any) -> str:
        response = self.client.post("/api/export/templates", json={"name": name, "settings": settings})
        assert response.status_code == 200, response.text
        return str(response.json()["id"])

    def export(self, chapter_ids: list[str] | None, template_id: str = "standard", document_id: str = "d1") -> Any:
        body = {"template_id": template_id, "format": "docx", "chapter_ids": chapter_ids}
        return self.client.post(f"/api/documents/{document_id}/export", json=body)

    def preview(self, chapter_id: str | None, document_id: str = "d1", **settings: Any) -> Any:
        body = {"settings": settings, "chapter_id": chapter_id}
        return self.client.post(f"/api/documents/{document_id}/export/template-preview", json=body)

    def last_used(self) -> str:
        return str(self.client.get("/api/export/templates?document_id=d1").json()["last_used_id"])


@pytest.fixture(name="world")
def fixture_world(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[_World]:
    for variable in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(variable, "Test")
    for variable in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(variable, "test@example.com")
    yield _World(tmp_path)
    set_export_template_service(None)
    set_export_service(None)


def lines(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [paragraph.text for paragraph in open_word(io.BytesIO(response.content)).paragraphs]


def file_name(response: Any) -> str:
    return unquote(response.headers["content-disposition"].removeprefix("attachment; filename*=UTF-8''"))


# ---------------------------------------------------------------- templates


def test_the_built_in_template_comes_first_and_is_read_only(world: _World) -> None:
    world.add_template("Atlantic", body={"size_pt": 11})

    body = world.client.get("/api/export/templates").json()

    assert [(template["name"], template["read_only"]) for template in body["templates"]] == [
        ("Standard manuscript", True),
        ("Atlantic", False),
    ]
    assert body["templates"][1]["settings"]["body"]["size_pt"] == 11
    assert body["last_used_id"] is None


def test_a_template_can_be_changed_and_deleted(world: _World) -> None:
    template_id = world.add_template()
    path = f"/api/export/templates/{template_id}"

    changed = world.client.put(path, json={"name": " Puffin ", "settings": {"body": {"size_pt": 10}}})

    assert (changed.json()["id"], changed.json()["name"], changed.json()["settings"]["body"]["size_pt"]) == (template_id, "Puffin", 10)
    assert world.client.delete(path).status_code == 204
    assert world.client.delete(path).status_code == 404
    assert world.client.put(path, json={"name": "x", "settings": {}}).status_code == 404


@pytest.mark.parametrize("name", ["PENGUIN", " penguin ", "standard MANUSCRIPT"])
def test_a_taken_name_is_refused(world: _World, name: str) -> None:
    world.add_template("Penguin")
    other = world.add_template("Other")

    assert world.client.post("/api/export/templates", json={"name": name, "settings": {}}).status_code == 409
    assert world.client.put(f"/api/export/templates/{other}", json={"name": name, "settings": {}}).status_code == 409


def test_the_built_in_template_cannot_be_changed(world: _World) -> None:
    assert world.client.put("/api/export/templates/standard", json={"name": "x", "settings": {}}).status_code == 403
    assert world.client.delete("/api/export/templates/standard").status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"name": " ", "settings": {}},
        {"name": "a\nb", "settings": {}},
        {"name": "x", "settings": {"running_header": {"text": "{surname}"}}},
        {"name": "x", "settings": {"page": {"margin_left_mm": 200}}},
        {"name": "x"},
    ],
)
def test_a_template_that_cannot_work_is_refused(world: _World, body: dict[str, Any]) -> None:
    assert world.client.post("/api/export/templates", json=body).status_code == 422


def test_another_accounts_templates_and_documents_read_as_not_found(world: _World) -> None:
    template_id = world.add_template()
    world.owner = world.bob

    assert len(world.client.get("/api/export/templates").json()["templates"]) == 1
    assert world.client.put(f"/api/export/templates/{template_id}", json={"name": "x", "settings": {}}).status_code == 404
    assert world.client.delete(f"/api/export/templates/{template_id}").status_code == 404
    assert world.export(None, template_id, "d2").status_code == 404
    for response in (
        world.export(None),
        world.preview("c1"),
        world.preview(None),
        world.client.get("/api/export/templates?document_id=d1"),
        world.client.post("/api/documents/d1/export/headings", json={"template_id": "standard"}),
        world.client.put("/api/documents/d1/export/last-template", json={"template_id": "standard"}),
    ):
        assert (response.status_code, response.json()["detail"]) == (404, "document_not_found: d1")


# ---------------------------------------------------------------- contact details


def test_contact_details_are_kept_per_account(world: _World) -> None:
    empty = dict.fromkeys(_CONTACT, "")
    assert world.client.get("/api/export/contact").json() == empty

    assert world.client.put("/api/export/contact", json=_CONTACT).json() == _CONTACT

    assert world.client.get("/api/export/contact").json() == _CONTACT
    world.owner = world.bob
    assert world.client.get("/api/export/contact").json() == empty


# ---------------------------------------------------------------- headings


def test_headings_follow_the_place_in_the_book_and_leave_out_characters(world: _World) -> None:
    template_id = world.add_template(chapter_heading={"name_shown": True, "name_position": "next_line"})

    body = world.client.post("/api/documents/d1/export/headings", json={"template_id": template_id}).json()

    assert body == {
        "headings": [
            {"chapter_id": "c0", "lines": ["Prologue"]},
            {"chapter_id": "c1", "lines": ["Chapter One", "Opening"]},
            {"chapter_id": "c2", "lines": ["Chapter Two", "Setup"]},
        ]
    }


# ---------------------------------------------------------------- export


def test_the_whole_document_has_a_title_page_and_every_chapter_but_the_characters(world: _World) -> None:
    world.client.put("/api/export/contact", json=_CONTACT)

    response = world.export(None)

    assert lines(response) == [
        "Ann Berg\tabout 3,000 words",
        "1 Road",
        "Town",
        "ann@example.com",
        "555",
        "LINCHPIN",
        "by Ann van der Berg",
        "Prologue",
        "“Hello,” said c0.",
        "Chapter One",
        "“Hello,” said c1.",
        "Chapter Two",
        "“Hello,” said c2.",
    ]
    assert file_name(response) == "Linchpin.docx"
    assert response.headers["content-type"].endswith("wordprocessingml.document")


@pytest.mark.parametrize(
    ("author", "legal_name", "byline", "header_name"),
    [
        (" ", "Ann Berg", "Ann Berg", "Berg"),
        ("abby", "Ann Berg", "Ann Berg", "Berg"),
        ("A. Penn", "Ann Berg", "A. Penn", "Penn"),
        ("abby", " ", "abby", "abby"),
    ],
)
def test_the_legal_name_is_the_byline_of_a_document_without_an_author_of_its_own(
    world: _World, author: str, legal_name: str, byline: str, header_name: str
) -> None:
    world.client.put("/api/export/contact", json={**_CONTACT, "legal_name": legal_name})
    world.documents["d1"].author = author

    exported = open_word(io.BytesIO(world.export(None).content))
    title_page = open_word(io.BytesIO(world.preview(None).content))
    chapter = open_word(io.BytesIO(world.preview("c1").content))

    for document in (exported, title_page):
        assert f"by {byline}" in [paragraph.text for paragraph in document.paragraphs]
    for document in (exported, chapter):
        assert document.sections[-1].header.paragraphs[0].text.startswith(f"{header_name} / ")
    assert exported.core_properties.author == byline


def test_an_empty_contact_detail_is_never_a_placeholder_in_an_exported_file(world: _World) -> None:
    assert lines(world.export(None))[:2] == ["\tabout 3,000 words", "LINCHPIN"]


def test_a_chosen_chapter_keeps_its_number_and_has_no_title_page(world: _World) -> None:
    response = world.export(["c2"])
    assert lines(response) == ["Chapter Two", "“Hello,” said c2."]
    assert file_name(response) == "Linchpin - Chapter Two.docx"


def test_chosen_chapters_come_out_in_document_order_even_when_they_are_all_chosen(world: _World) -> None:
    response = world.export(["c2", "c0", "c1", "c0"])
    assert [line for line in lines(response) if "Hello" not in line] == ["Prologue", "Chapter One", "Chapter Two"]
    assert file_name(response) == "Linchpin - chapters.docx"


def test_the_template_decides_the_look_and_the_document_its_kind_of_quotes(world: _World) -> None:
    template_id = world.add_template(text={"dialogue_quotes": "single"}, title_page={"enabled": False})

    assert lines(world.export(None, template_id))[1] == "‘Hello,’ said c0."
    world.documents["d1"].dialogue_quotes = "single"
    assert lines(world.export(None, template_id))[1] == "“Hello,” said c0."


@pytest.mark.parametrize("chapter_ids", [[], ["m1"], ["c1", "m1"], ["elsewhere"]])
def test_chapters_that_cannot_be_exported_are_refused(world: _World, chapter_ids: list[str]) -> None:
    response = world.export(chapter_ids)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("export_refused: ")


def test_a_document_of_characters_alone_cannot_be_exported(world: _World) -> None:
    assert world.export(None, document_id="empty").status_code == 422


def test_an_unknown_format_or_an_unsaid_scope_is_refused(world: _World) -> None:
    path = "/api/documents/d1/export"
    assert world.client.post(path, json={"template_id": "standard", "format": "pdf", "chapter_ids": None}).status_code == 422
    assert world.client.post(path, json={"template_id": "standard", "format": "docx"}).status_code == 422


def test_an_unknown_template_is_not_found(world: _World) -> None:
    assert world.export(None, "gone").json()["detail"] == "template_not_found: gone"


@pytest.mark.parametrize("content", [b"---\nid: c1\n", b"\xff\xfe\x00bad"])
def test_a_chapter_that_cannot_be_read_stops_the_export_and_is_named(world: _World, content: bytes) -> None:
    world.files.chapter_file("Linchpin", "", "Opening 1", "Chapter").write_bytes(content)

    response = world.export(None)

    assert response.status_code == 422
    assert response.json()["detail"].startswith("chapter_unreadable: Opening 1: ")
    assert world.export(["c2"]).status_code == 200


def test_a_chapter_without_a_file_has_it_written_first(world: _World) -> None:
    path = world.files.chapter_file("Linchpin", "", "Setup 8", "Chapter")
    path.unlink()

    assert lines(world.export(["c2"])) == ["Chapter Two", "From the graph."]
    assert path.is_file()


def test_the_documents_lock_is_taken_once_for_all_chapters(world: _World) -> None:
    world.files.chapter_file("Linchpin", "", "Setup 8", "Chapter").unlink()
    world.export(None)
    assert world.locks.shared_calls == ["d1"]


# ---------------------------------------------------------------- the last template used


def test_only_a_saved_file_changes_the_template_last_used(world: _World) -> None:
    template_id = world.add_template()
    assert world.last_used() == "standard"
    world.export(None, template_id)
    assert world.last_used() == "standard"

    path = "/api/documents/d1/export/last-template"
    assert world.client.put(path, json={"template_id": template_id}).status_code == 204
    assert world.last_used() == template_id
    assert world.client.put(path, json={"template_id": "gone"}).status_code == 404
    assert world.last_used() == template_id
    assert world.client.put(path, json={"template_id": "standard"}).status_code == 204
    assert world.last_used() == "standard"


def test_deleting_the_last_template_used_goes_back_to_the_built_in_one(world: _World) -> None:
    template_id = world.add_template()
    world.client.put("/api/documents/d1/export/last-template", json={"template_id": template_id})
    world.client.delete(f"/api/export/templates/{template_id}")
    assert world.last_used() == "standard"


# ---------------------------------------------------------------- template previews


def test_a_title_page_preview_shows_placeholders_for_empty_details(world: _World) -> None:
    world.client.put("/api/export/contact", json={**_CONTACT, "address": "", "phone": " "})
    assert lines(world.preview(None)) == [
        "Ann Berg\tabout 3,000 words",
        "Address",
        "ann@example.com",
        "Phone",
        "LINCHPIN",
        "by Ann van der Berg",
    ]


def test_a_chapter_preview_uses_the_unsaved_settings_and_saves_nothing(world: _World) -> None:
    response = world.preview("c2", chapter_heading={"label": "Part", "number": "digits"})
    assert lines(response) == ["Part 2", "“Hello,” said c2."]
    assert len(world.client.get("/api/export/templates").json()["templates"]) == 1


def test_a_preview_is_checked_like_a_template_and_an_export(world: _World) -> None:
    assert world.preview("m1").status_code == 422
    assert world.preview("c1", page={"margin_left_mm": 200}).status_code == 422
    assert world.preview(None, title_page={"enabled": False}).status_code == 422
