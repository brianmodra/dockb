"""Tests for FastAPI route handlers.

Uses mocked services and ``TestClient`` — no Neo4j required.
"""

# pylint: disable=unused-argument,too-many-lines

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dockb.exceptions import ChapterAfterNotFoundError, ChapterAnalysisUnavailableError, ChapterCategoryMismatchError, DuplicateTitleError
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.formatting import FormatRun, Style, Weight
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.services.chapter_front_matter import CharacterAttributes
from dockb.services.crud_services import ChapterSaveResult

_SETTINGS = ("nightly_attribution", "nightly_pov_analysis", "nightly_passage_index", "nightly_voice_analysis", "pov_suggestions")

# ---------------------------------------------------------------------------
# Helpers: mock services
# ---------------------------------------------------------------------------


def _make_doc(
    doc_id: str = "d1",
    title: str = "Test",
    author: str = "A",
    narrative_perspective: str = "",
) -> Document:
    return Document(
        id=doc_id,
        title=title,
        author=author,
        state=DataState.SYNC,
        narrative_perspective=narrative_perspective,
    )


def _make_chapter(ch_id: str = "c1", title: str = "Ch1") -> Chapter:
    return Chapter(id=ch_id, title=title, state=DataState.SYNC)


def _make_paragraph(p_id: str = "p1") -> Paragraph:
    return Paragraph(id=p_id, state=DataState.SYNC)


def _make_sentence(s_id: str = "s1", text: str = "Hello.") -> Sentence:
    s = Sentence(id=s_id, state=DataState.SYNC)
    s.set_text(text)
    return s


class MockDocumentService:
    def __init__(self) -> None:
        self._docs: dict[str, Document] = {}

    def list_all(self, owner: str = "") -> list[dict[str, str]]:
        return [
            {
                "id": d.id,
                "title": d.title,
                "author": d.author,
                "narrative_perspective": d.narrative_perspective,
                "nightly_attribution": d.nightly_attribution,
                "nightly_pov_analysis": d.nightly_pov_analysis,
                "nightly_passage_index": d.nightly_passage_index,
                "nightly_voice_analysis": d.nightly_voice_analysis,
                "pov_suggestions": d.pov_suggestions,
                "dialogue_quotes": d.dialogue_quotes,
                "header_name": d.header_name,
            }
            for d in self._docs.values()
        ]

    def get(self, document_id: str, owner: str = "") -> Document | None:
        return self._docs.get(document_id)

    def get_attrs(self, document_id: str, owner: str = "") -> dict[str, str] | None:
        doc = self._docs.get(document_id)
        if doc is None:
            return None
        return {
            "id": doc.id,
            "title": doc.title,
            "author": doc.author,
            "narrative_perspective": doc.narrative_perspective,
            "nightly_attribution": doc.nightly_attribution,
            "nightly_pov_analysis": doc.nightly_pov_analysis,
            "nightly_passage_index": doc.nightly_passage_index,
            "nightly_voice_analysis": doc.nightly_voice_analysis,
            "pov_suggestions": doc.pov_suggestions,
            "dialogue_quotes": doc.dialogue_quotes,
            "header_name": doc.header_name,
        }

    def open(self, document_id: str, owner: str = "") -> Document | None:
        return self._docs.get(document_id)

    def get_info(self, document_id: str, owner: str = "") -> dict[str, int] | None:
        if document_id not in self._docs:
            return None
        return {"word_count": 12}

    def create(
        self,
        document_id: str,
        title: str,
        author: str,
        owner: str = "",
        narrative_perspective: str = "",
        nightly_attribution: bool = False,
        nightly_pov_analysis: bool = False,
        nightly_passage_index: bool = False,
        nightly_voice_analysis: bool = False,
        pov_suggestions: bool = False,
        dialogue_quotes: str | None = None,
        header_name: str | None = None,
    ) -> Document:
        if any(d.title == title for d in self._docs.values()):
            raise DuplicateTitleError(title)
        doc = _make_doc(document_id, title, author, narrative_perspective)
        doc.nightly_attribution = nightly_attribution
        doc.nightly_pov_analysis = nightly_pov_analysis
        doc.nightly_passage_index = nightly_passage_index
        doc.nightly_voice_analysis = nightly_voice_analysis
        doc.pov_suggestions = pov_suggestions
        if dialogue_quotes is not None:
            doc.dialogue_quotes = dialogue_quotes
        if header_name is not None:
            doc.header_name = header_name
        self._docs[document_id] = doc
        return doc

    def update(  # pylint: disable=too-many-locals
        self,
        document_id: str,
        title: str,
        author: str,
        owner: str = "",
        narrative_perspective: str = "",
        nightly_attribution: bool = False,
        nightly_pov_analysis: bool = False,
        nightly_passage_index: bool = False,
        nightly_voice_analysis: bool = False,
        pov_suggestions: bool = False,
        dialogue_quotes: str | None = None,
        header_name: str | None = None,
    ) -> Document | None:
        doc = self._docs.get(document_id)
        if doc is None:
            return None
        for other_id, other in self._docs.items():
            if other_id != document_id and other.title.lower() == title.lower():
                raise DuplicateTitleError(title)
        doc.title = title
        doc.author = author
        doc.narrative_perspective = narrative_perspective
        doc.nightly_attribution = nightly_attribution
        doc.nightly_pov_analysis = nightly_pov_analysis
        doc.nightly_passage_index = nightly_passage_index
        doc.nightly_voice_analysis = nightly_voice_analysis
        doc.pov_suggestions = pov_suggestions
        if dialogue_quotes is not None:
            doc.dialogue_quotes = dialogue_quotes
        if header_name is not None:
            doc.header_name = header_name
        return doc

    def delete(self, document_id: str, owner: str = "") -> bool:
        return self._docs.pop(document_id, None) is not None


class MockChapterService:
    def __init__(self) -> None:
        self._chapters: dict[str, Chapter] = {}
        self._owners: dict[str, str] = {}
        self._documents: dict[str, str] = {}
        self._readonly_calls: list[bool] = []

    def list_by_document(self, document_id: str, owner: str = "") -> list[dict[str, str]]:
        return [{"id": ch.id, "title": ch.title, "act": ch.act} for ch in self._chapters.values()]

    def get(self, chapter_id: str, owner: str = "") -> Chapter | None:
        return self._chapters.get(chapter_id)

    def word_frequency(self, document_id: str, owner: str = "") -> dict[str, object] | None:
        return {"names": [], "phrases": [[{"text": "eyes", "count": 2}]]} if document_id == "d1" else None

    def chapters_with_words(self, document_id: str, words: str, owner: str = "") -> list[str] | None:
        if not words.strip():
            return None
        return [ch.id for ch in self._chapters.values() if words.lower() in ch.title.lower()]

    def open(self, chapter_id: str, owner: str = "") -> Chapter | None:
        return self._chapters.get(chapter_id)

    def create(
        self,
        chapter_id: str,
        title: str,
        document_id: str,
        after_chapter_id: str | None = None,
        category: str = "Chapter",
        owner: str = "",
        **_character: object,
    ) -> Chapter:
        for ch_id, ch in self._chapters.items():
            if self._owners.get(ch_id) == document_id and ch.title.lower() == title.lower():
                raise DuplicateTitleError(title)
        ch = _make_chapter(chapter_id, title)
        self._chapters[chapter_id] = ch
        self._owners[chapter_id] = document_id
        return ch

    def update(self, chapter_id: str, title: str, owner: str = "") -> Chapter | None:
        ch = self._chapters.get(chapter_id)
        if ch is None:
            return None
        owner = self._owners.get(chapter_id)
        for ch_id, other in self._chapters.items():
            if ch_id != chapter_id and other.title.lower() == title.lower() and self._owners.get(ch_id) == owner:
                raise DuplicateTitleError(title)
        ch.title = title
        return ch

    def delete(self, chapter_id: str, owner: str = "") -> bool:
        return self._chapters.pop(chapter_id, None) is not None

    def move(self, chapter_id: str, after_chapter_id: str | None, owner: str = "") -> Chapter | None:
        if chapter_id not in self._chapters:
            return None
        if after_chapter_id is not None and after_chapter_id not in self._chapters:
            raise ChapterAfterNotFoundError(after_chapter_id)
        return self._chapters[chapter_id]

    def renumber(self, document_id: str, owner: str = "") -> list[dict[str, str]] | None:  # pylint: disable=unused-argument
        return []

    def set_pov(self, chapter_id: str, name: str, owner: str = "") -> dict[str, object] | None:
        if chapter_id not in self._chapters:
            return None
        return {"applied": True, "pov": None, "warning": None}

    def open_document(self, chapter_id: str, owner: str = "", readonly: bool = False) -> str | None:
        self._readonly_calls.append(readonly)
        if chapter_id not in self._chapters:
            return None
        return self._documents.setdefault(chapter_id, "# New\n")

    def save_document(self, chapter_id: str, content: str, owner: str = "") -> SimpleNamespace:
        if chapter_id not in self._chapters:
            return None
        self._documents[chapter_id] = content
        return SimpleNamespace(
            content=content,
            summary=SimpleNamespace(
                created=False, changed=1, added=0, deleted=0, warnings=["The pov 'X' did not match any character chapter"]
            ),
        )


class MockParagraphService:
    def __init__(self) -> None:
        self._paragraphs: dict[str, Paragraph] = {}

    def list_by_chapter(self, chapter_id: str, owner: str = "") -> list[dict[str, str]]:
        return [{"id": p.id} for p in self._paragraphs.values()]

    def get(self, paragraph_id: str, owner: str = "") -> Paragraph | None:
        return self._paragraphs.get(paragraph_id)

    def create(
        self,
        paragraph_id: str,
        content: list[Sentence],
        chapter_id: str,
        owner: str = "",
        layout_kind: str = "normal",
        layout_variant: str = "",
    ) -> Paragraph:
        p = _make_paragraph(paragraph_id)
        p.layout_kind = layout_kind
        p.layout_variant = layout_variant
        for s in content:
            p.append_child(s)
        self._paragraphs[paragraph_id] = p
        return p

    def update(
        self,
        paragraph_id: str,
        content: list[Sentence],
        chapter_id: str | None = None,
        owner: str = "",
        layout_kind: str = "normal",
        layout_variant: str = "",
    ) -> Paragraph | None:
        p = self._paragraphs.get(paragraph_id)
        if p is None:
            return None
        p.layout_kind = layout_kind
        p.layout_variant = layout_variant
        for s in content:
            p.append_child(s)
        return p

    def delete(self, paragraph_id: str, owner: str = "") -> bool:
        return self._paragraphs.pop(paragraph_id, None) is not None


class MockSentenceService:
    def __init__(self) -> None:
        self._sentences: dict[str, Sentence] = {}

    def list_by_paragraph(self, paragraph_id: str, owner: str = "") -> list[dict[str, str]]:
        return [{"id": s.id} for s in self._sentences.values()]

    def get(self, sentence_id: str, owner: str = "") -> Sentence | None:
        return self._sentences.get(sentence_id)

    def create(
        self,
        sentence_id: str,
        text: str,
        paragraph_id: str,
        owner: str = "",
        format_runs: list[FormatRun] | tuple[FormatRun, ...] = (),
    ) -> Sentence:
        s = _make_sentence(sentence_id, text)
        s.format_runs = list(format_runs)
        self._sentences[sentence_id] = s
        return s

    def update(
        self,
        sentence_id: str,
        text: str,
        paragraph_id: str | None = None,
        owner: str = "",
        format_runs: list[FormatRun] | tuple[FormatRun, ...] = (),
    ) -> Sentence | None:
        s = self._sentences.get(sentence_id)
        if s is None:
            return None
        s.set_text(text)
        s.format_runs = list(format_runs)
        return s

    def delete(self, sentence_id: str, owner: str = "") -> bool:
        return self._sentences.pop(sentence_id, None) is not None


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def _build_app(
    doc_svc: MockDocumentService | None = None,
    ch_svc: MockChapterService | None = None,
    para_svc: MockParagraphService | None = None,
    sent_svc: MockSentenceService | None = None,
) -> FastAPI:
    from dockb.controllers.chapters import router as chapters_router
    from dockb.controllers.chapters import set_ch_service
    from dockb.controllers.documents import router as documents_router
    from dockb.controllers.documents import set_doc_service
    from dockb.controllers.paragraphs import router as paragraphs_router
    from dockb.controllers.paragraphs import set_para_service
    from dockb.controllers.sentences import router as sentences_router
    from dockb.controllers.sentences import set_sent_service

    set_doc_service(doc_svc or MockDocumentService())
    set_ch_service(ch_svc or MockChapterService())
    set_para_service(para_svc or MockParagraphService())
    set_sent_service(sent_svc or MockSentenceService())

    from dockb.controllers.auth import get_current_user, get_owner

    app = FastAPI()
    app.include_router(documents_router)
    app.include_router(chapters_router)
    app.include_router(paragraphs_router)
    app.include_router(sentences_router)
    app.dependency_overrides[get_current_user] = lambda: "acct-1"
    app.dependency_overrides[get_owner] = lambda: "acct-1"
    return app


# ---------------------------------------------------------------------------
# Document routes
# ---------------------------------------------------------------------------


class TestDocumentRoutes:  # pylint: disable=too-many-public-methods
    def setup_method(self) -> None:
        self.svc = MockDocumentService()
        self.app = _build_app(doc_svc=self.svc)
        self.client = TestClient(self.app)

    def test_list_documents_empty(self) -> None:
        resp = self.client.get("/api/documents")
        assert resp.status_code == 200
        assert resp.json() == []

    def test_list_documents(self) -> None:
        self.svc.create("d1", "T1", "A1")
        resp = self.client.get("/api/documents")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["attrs"]["id"] == "d1"
        assert data[0]["attrs"]["title"] == "T1"
        assert data[0]["attrs"]["author"] == "A1"
        assert data[0]["chapter_summaries"] == []

    def test_list_documents_carries_the_narrative_perspective(self) -> None:
        self.svc.create("d1", "T1", "A1", narrative_perspective="first_person")
        resp = self.client.get("/api/documents")
        assert resp.json()[0]["attrs"]["narrative_perspective"] == "first_person"

    def test_narrative_perspectives_route_is_not_shadowed_by_the_id_route(self) -> None:
        resp = self.client.get("/api/documents/narrative-perspectives")
        assert resp.status_code == 200

    def test_narrative_perspectives_route_lists_the_vocabulary(self) -> None:
        resp = self.client.get("/api/documents/narrative-perspectives")
        perspectives = resp.json()["perspectives"]
        assert len(perspectives) == 21
        assert perspectives[0] == {"code": "first_person", "label": "First Person"}
        assert {"code": "third_person_deep_pov", "label": "Third Person Deep POV"} in perspectives
        assert {"code": "epistolary", "label": "Epistolary"} in perspectives

    def test_get_document_not_found(self) -> None:
        resp = self.client.get("/api/documents/nonexistent")
        assert resp.status_code == 404

    def test_get_document(self) -> None:
        self.svc.create("d1", "Faith", "Paul")
        resp = self.client.get("/api/documents/d1")
        assert resp.status_code == 200
        data = resp.json()
        assert data["attrs"]["id"] == "d1"
        assert data["attrs"]["title"] == "Faith"
        assert data["attrs"]["author"] == "Paul"
        assert data["chapter_summaries"] == []

    def test_get_document_carries_the_narrative_perspective(self) -> None:
        self.svc.create("d1", "Faith", "Paul", narrative_perspective="third_person_limited")
        resp = self.client.get("/api/documents/d1")
        assert resp.json()["attrs"]["narrative_perspective"] == "third_person_limited"

    def test_get_document_attrs(self) -> None:
        self.svc.create("d1", "Faith", "Paul", narrative_perspective="first_person")
        resp = self.client.get("/api/documents/d1/attrs")
        assert resp.status_code == 200
        assert resp.json() == {
            "id": "d1",
            "title": "Faith",
            "author": "Paul",
            "narrative_perspective": "first_person",
            "nightly_attribution": False,
            "nightly_pov_analysis": False,
            "nightly_passage_index": False,
            "nightly_voice_analysis": False,
            "pov_suggestions": False,
            "dialogue_quotes": "double",
            "header_name": "",
        }

    def test_get_document_attrs_not_found(self) -> None:
        resp = self.client.get("/api/documents/nonexistent/attrs")
        assert resp.status_code == 404

    def test_get_document_info(self) -> None:
        self.svc.create("d1", "Faith", "Paul")
        resp = self.client.get("/api/documents/d1/info")
        assert resp.status_code == 200
        assert resp.json() == {"word_count": 12}

    def test_get_document_info_not_found(self) -> None:
        resp = self.client.get("/api/documents/nonexistent/info")
        assert resp.status_code == 404

    def test_create_document_passes_the_narrative_perspective(self) -> None:
        resp = self.client.post(
            "/api/documents",
            json={
                "attrs": {
                    "id": "d1",
                    "title": "T",
                    "author": "A",
                    "narrative_perspective": "first_person",
                }
            },
        )
        assert resp.status_code == 200
        assert self.svc._docs["d1"].narrative_perspective == "first_person"

    def test_create_document_rejects_an_unknown_narrative_perspective(self) -> None:
        resp = self.client.post(
            "/api/documents",
            json={
                "attrs": {
                    "id": "d1",
                    "title": "T",
                    "author": "A",
                    "narrative_perspective": "unknown",
                }
            },
        )
        assert resp.status_code == 422

    def test_create_document(self) -> None:
        resp = self.client.post(
            "/api/documents",
            json={"attrs": {"id": "d1", "title": "T", "author": "A"}},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"]["code"] == "ok"
        assert data["status"]["message"] == "success"

    def test_create_document_requires_id(self) -> None:
        resp = self.client.post(
            "/api/documents",
            json={"attrs": {"title": "T", "author": "A"}},
        )
        assert resp.status_code == 422

    def test_create_document_duplicate_title_conflict(self) -> None:
        self.svc.create("d1", "T", "A")
        resp = self.client.post(
            "/api/documents",
            json={"attrs": {"id": "d2", "title": "T", "author": "A"}},
        )
        assert resp.status_code == 409

    def test_update_document(self) -> None:
        self.svc.create("d1", "Old", "Old")
        resp = self.client.put(
            "/api/documents/d1",
            json={"attrs": {"title": "New", "author": "New"}},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"]["code"] == "ok"

    def test_update_document_passes_the_narrative_perspective(self) -> None:
        self.svc.create("d1", "Old", "Old")
        resp = self.client.put(
            "/api/documents/d1",
            json={
                "attrs": {
                    "title": "Old",
                    "author": "Old",
                    "narrative_perspective": "second_person",
                }
            },
        )
        assert resp.status_code == 200
        assert self.svc._docs["d1"].narrative_perspective == "second_person"

    def test_update_document_clears_the_narrative_perspective_when_omitted(self) -> None:
        self.svc.create("d1", "Old", "Old", narrative_perspective="epistolary")
        resp = self.client.put(
            "/api/documents/d1",
            json={"attrs": {"title": "Old", "author": "Old"}},
        )
        assert resp.status_code == 200
        assert self.svc._docs["d1"].narrative_perspective == ""

    def test_the_dialogue_quotes_travel_with_the_document(self) -> None:
        attrs = {"id": "d1", "title": "Faith", "author": "Paul", "dialogue_quotes": "single"}
        assert self.client.post("/api/documents", json={"attrs": attrs}).status_code == 200

        assert self.client.get("/api/documents").json()[0]["attrs"]["dialogue_quotes"] == "single"
        assert self.client.get("/api/documents/d1").json()["attrs"]["dialogue_quotes"] == "single"
        assert self.client.get("/api/documents/d1/attrs").json()["dialogue_quotes"] == "single"

        assert self.client.put("/api/documents/d1", json={"attrs": attrs | {"dialogue_quotes": "double"}}).status_code == 200
        assert self.svc._docs["d1"].dialogue_quotes == "double"

    def test_the_header_name_travels_with_the_document(self) -> None:
        attrs = {"id": "d1", "title": "Faith", "author": "Ann van der Berg", "header_name": "van der Berg"}
        assert self.client.post("/api/documents", json={"attrs": attrs}).status_code == 200

        assert self.client.get("/api/documents").json()[0]["attrs"]["header_name"] == "van der Berg"
        assert self.client.get("/api/documents/d1").json()["attrs"]["header_name"] == "van der Berg"
        assert self.client.get("/api/documents/d1/attrs").json()["header_name"] == "van der Berg"

        without = {key: value for key, value in attrs.items() if key != "header_name"}
        assert self.client.put("/api/documents/d1", json={"attrs": without}).status_code == 200
        assert self.svc._docs["d1"].header_name == "van der Berg"
        assert self.client.put("/api/documents/d1", json={"attrs": attrs | {"header_name": ""}}).status_code == 200
        assert self.svc._docs["d1"].header_name == ""

    def test_unknown_dialogue_quotes_are_refused(self) -> None:
        attrs = {"id": "d1", "title": "Faith", "author": "Paul", "dialogue_quotes": "triple"}
        assert self.client.post("/api/documents", json={"attrs": attrs}).status_code == 422

    @pytest.mark.parametrize("setting", _SETTINGS)
    def test_an_ai_setting_travels_with_the_document(self, setting: str) -> None:
        attrs = {"id": "d1", "title": "Faith", "author": "Paul", setting: True}
        self.client.post("/api/documents", json={"attrs": attrs})
        assert self.client.get("/api/documents/d1/attrs").json()[setting] is True
        assert self.client.get("/api/documents/d1").json()["attrs"][setting] is True
        assert self.client.get("/api/documents").json()[0]["attrs"][setting] is True
        assert self._ai_settings_that_are_on() == [setting]

        self.client.put("/api/documents/d1", json={"attrs": {"title": "Faith", "author": "Paul"}})
        assert self._ai_settings_that_are_on() == []

        self.client.put("/api/documents/d1", json={"attrs": attrs})
        assert self._ai_settings_that_are_on() == [setting]

    def _ai_settings_that_are_on(self) -> list[str]:
        attrs = self.client.get("/api/documents/d1/attrs").json()
        return [name for name in _SETTINGS if attrs[name]]

    def test_update_document_rejects_an_unknown_narrative_perspective(self) -> None:
        self.svc.create("d1", "Old", "Old")
        resp = self.client.put(
            "/api/documents/d1",
            json={
                "attrs": {
                    "title": "Old",
                    "author": "Old",
                    "narrative_perspective": "unknown",
                }
            },
        )
        assert resp.status_code == 422

    def test_update_document_duplicate_title_conflict(self) -> None:
        self.svc.create("d1", "Alpha", "A")
        self.svc.create("d2", "Beta", "B")
        resp = self.client.put(
            "/api/documents/d2",
            json={"attrs": {"title": "ALPHA", "author": "B"}},
        )
        assert resp.status_code == 409

    def test_update_document_not_found(self) -> None:
        resp = self.client.put(
            "/api/documents/nonexistent",
            json={"attrs": {"title": "T", "author": "A"}},
        )
        assert resp.status_code == 404

    def test_delete_document(self) -> None:
        self.svc.create("d1", "T", "A")
        resp = self.client.delete("/api/documents/d1")
        assert resp.status_code == 200
        assert resp.json()["status"]["code"] == "ok"

    def test_delete_document_not_found(self) -> None:
        resp = self.client.delete("/api/documents/nonexistent")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Chapter routes
# ---------------------------------------------------------------------------


class TestChapterRoutes:  # pylint: disable=too-many-public-methods
    def setup_method(self) -> None:
        self.doc_svc = MockDocumentService()
        self.ch_svc = MockChapterService()
        self.app = _build_app(doc_svc=self.doc_svc, ch_svc=self.ch_svc)
        self.client = TestClient(self.app)

    def test_list_chapters_empty(self) -> None:
        resp = self.client.get("/api/chapters", params={"document": "d1"})
        assert resp.status_code == 200
        assert resp.json() == []

    def test_list_chapters_carries_act(self) -> None:
        ch = Chapter(id="c1", title="Intro", act="Act I")
        self.ch_svc._chapters["c1"] = ch
        resp = self.client.get("/api/chapters", params={"document": "d1"})
        assert resp.status_code == 200
        data = resp.json()
        assert data == [{"id": "c1", "title": "Intro", "act": "Act I"}]

    def test_word_frequency_answers_the_report(self) -> None:
        resp = self.client.get("/api/documents/d1/word-frequency")
        assert resp.status_code == 200
        assert resp.json() == {"names": [], "phrases": [[{"text": "eyes", "count": 2}]]}

    def test_word_frequency_of_an_absent_document_is_404(self) -> None:
        assert self.client.get("/api/documents/nonexistent/word-frequency").status_code == 404

    def test_word_match_answers_the_matching_chapter_ids(self) -> None:
        self.ch_svc._chapters["c1"] = Chapter(id="c1", title="The cat")
        self.ch_svc._chapters["c2"] = Chapter(id="c2", title="A dog")
        with patch.object(self.ch_svc, "chapters_with_words", wraps=self.ch_svc.chapters_with_words) as match:
            resp = self.client.get("/api/chapters/word-match", params={"document": "d1", "words": "cat"})
        assert resp.status_code == 200
        assert resp.json() == {"chapter_ids": ["c1"]}
        match.assert_called_once_with("d1", "cat", owner="acct-1")

    def test_word_match_refuses_blank_words(self) -> None:
        resp = self.client.get("/api/chapters/word-match", params={"document": "d1", "words": "  "})
        assert resp.status_code == 422

    def test_get_chapter_not_found(self) -> None:
        resp = self.client.get("/api/chapters/nonexistent")
        assert resp.status_code == 404

    def test_get_chapter(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        resp = self.client.get("/api/chapters/c1")
        assert resp.status_code == 200
        data = resp.json()
        assert data["type"] == "chapter"
        assert data["attrs"]["id"] == "c1"
        assert data["attrs"]["title"] == "Intro"
        assert data["content"] == []

    def test_get_chapter_carries_act(self) -> None:
        ch = Chapter(id="c1", title="Intro", act="Act I")
        self.ch_svc._chapters["c1"] = ch
        resp = self.client.get("/api/chapters/c1")
        assert resp.status_code == 200
        assert resp.json()["attrs"]["act"] == "Act I"

    def test_get_chapter_calls_open(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        with patch.object(self.ch_svc, "open", wraps=self.ch_svc.open) as open_mock:
            self.client.get("/api/chapters/c1")
            open_mock.assert_called_once_with("c1", owner="acct-1")

    def test_create_chapter(self) -> None:
        resp = self.client.post(
            "/api/chapters",
            json={
                "attrs": {"id": "c1", "title": "Ch1"},
                "relations": {"document_id": "d1"},
            },
        )
        assert resp.status_code == 200
        assert resp.json()["status"]["code"] == "ok"

    def test_create_chapter_duplicate_title_conflict(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        resp = self.client.post(
            "/api/chapters",
            json={
                "attrs": {"id": "c2", "title": "INTRO"},
                "relations": {"document_id": "d1"},
            },
        )
        assert resp.status_code == 409

    def test_create_chapter_passes_after_chapter_id(self) -> None:
        with patch.object(self.ch_svc, "create", wraps=self.ch_svc.create) as create_mock:
            resp = self.client.post(
                "/api/chapters",
                json={
                    "attrs": {"id": "c2", "title": "Ch2"},
                    "relations": {"document_id": "d1", "after_chapter_id": "c1"},
                },
            )
        assert resp.status_code == 200
        create_mock.assert_called_once_with(
            chapter_id="c2",
            title="Ch2",
            document_id="d1",
            after_chapter_id="c1",
            category="Chapter",
            owner="acct-1",
            first_name="",
            surname="",
            age=None,
            location="",
            gender=None,
        )

    def test_create_character_chapter_passes_its_details(self) -> None:
        with patch.object(self.ch_svc, "create", wraps=self.ch_svc.create) as create_mock:
            resp = self.client.post(
                "/api/chapters",
                json={
                    "attrs": {
                        "id": "c2",
                        "title": "Tobi Smith",
                        "category": "Character",
                        "first_name": "Tobi",
                        "surname": "Smith",
                        "age": 32,
                        "location": "Leeds",
                        "gender": "male",
                    },
                    "relations": {"document_id": "d1"},
                },
            )
        assert resp.status_code == 200
        assert create_mock.call_args.kwargs["first_name"] == "Tobi"
        assert create_mock.call_args.kwargs["surname"] == "Smith"
        assert create_mock.call_args.kwargs["age"] == 32
        assert create_mock.call_args.kwargs["location"] == "Leeds"
        assert create_mock.call_args.kwargs["gender"] == "male"

    def test_create_chapter_rejects_an_unknown_gender(self) -> None:
        resp = self.client.post(
            "/api/chapters",
            json={
                "attrs": {"id": "c2", "title": "Tobi", "category": "Character", "gender": "other"},
                "relations": {"document_id": "d1"},
            },
        )
        assert resp.status_code == 422

    def test_create_chapter_after_not_found(self) -> None:
        with patch.object(self.ch_svc, "create", side_effect=ChapterAfterNotFoundError("ghost")):
            resp = self.client.post(
                "/api/chapters",
                json={
                    "attrs": {"id": "c2", "title": "Ch2"},
                    "relations": {"document_id": "d1", "after_chapter_id": "ghost"},
                },
            )
        assert resp.status_code == 404

    def test_update_chapter(self) -> None:
        self.ch_svc.create("c1", "Old", "d1")
        resp = self.client.put(
            "/api/chapters/c1",
            json={"attrs": {"title": "New"}},
        )
        assert resp.status_code == 200

    def test_update_chapter_duplicate_title_conflict(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        self.ch_svc.create("c2", "Body", "d1")
        resp = self.client.put(
            "/api/chapters/c2",
            json={"attrs": {"title": "INTRO"}},
        )
        assert resp.status_code == 409

    def test_update_chapter_not_found(self) -> None:
        resp = self.client.put(
            "/api/chapters/nonexistent",
            json={"attrs": {"title": "T"}},
        )
        assert resp.status_code == 404

    def test_delete_chapter(self) -> None:
        self.ch_svc.create("c1", "T", "d1")
        resp = self.client.delete("/api/chapters/c1")
        assert resp.status_code == 200

    def test_delete_chapter_not_found(self) -> None:
        resp = self.client.delete("/api/chapters/nonexistent")
        assert resp.status_code == 404

    def test_reorder_chapter(self) -> None:
        self.ch_svc.create("c1", "Ch1", "d1")
        self.ch_svc.create("c3", "Ch3", "d1")
        with patch.object(self.ch_svc, "move", wraps=self.ch_svc.move) as move_mock:
            resp = self.client.post(
                "/api/chapters/c3/reorder",
                json={"after_chapter_id": "c1"},
            )
        assert resp.status_code == 200
        assert resp.json()["status"]["code"] == "ok"
        move_mock.assert_called_once_with(chapter_id="c3", after_chapter_id="c1", owner="acct-1")

    def test_reorder_chapter_first(self) -> None:
        self.ch_svc.create("c1", "Ch1", "d1")
        self.ch_svc.create("c2", "Ch2", "d1")
        with patch.object(self.ch_svc, "move", wraps=self.ch_svc.move) as move_mock:
            resp = self.client.post(
                "/api/chapters/c2/reorder",
                json={"after_chapter_id": None},
            )
        assert resp.status_code == 200
        move_mock.assert_called_once_with(chapter_id="c2", after_chapter_id=None, owner="acct-1")

    def test_reorder_chapter_not_found(self) -> None:
        resp = self.client.post(
            "/api/chapters/nonexistent/reorder",
            json={"after_chapter_id": None},
        )
        assert resp.status_code == 404

    def test_reorder_after_unknown_chapter(self) -> None:
        self.ch_svc.create("c1", "Ch1", "d1")
        resp = self.client.post(
            "/api/chapters/c1/reorder",
            json={"after_chapter_id": "ghost"},
        )
        assert resp.status_code == 404

    def test_reorder_rejects_cross_category(self) -> None:
        with patch.object(self.ch_svc, "move", side_effect=ChapterCategoryMismatchError("c1")):
            resp = self.client.post(
                "/api/chapters/c1/reorder",
                json={"after_chapter_id": None},
            )
        assert resp.status_code == 409

    def test_leaving_a_chapter_has_no_route_because_model_work_waits_for_after_hours(self) -> None:
        resp = self.client.post("/api/chapters/c1/left")

        assert resp.status_code in (404, 405)

    def test_analysing_a_chapter_says_whether_every_paragraph_was_judged(self) -> None:
        with patch.object(self.ch_svc, "analyse", create=True, return_value=False) as analyse:
            resp = self.client.post("/api/chapters/c1/analyse")

        assert resp.status_code == 200
        assert resp.json() == {"complete": False}
        assert analyse.call_args.args == ("c1",)

    def test_an_analysis_that_cannot_run_says_why(self) -> None:
        failures = [
            (ChapterCategoryMismatchError("c1"), 409),
            (ChapterAnalysisUnavailableError("OPENAI_API_KEY is not set"), 503),
            (TimeoutError(), 504),
        ]
        for error, status in failures:
            with patch.object(self.ch_svc, "analyse", create=True, side_effect=error):
                assert self.client.post("/api/chapters/c1/analyse").status_code == status

    def test_set_pov_applies(self) -> None:
        self.ch_svc.create("c1", "Ch1", "d1")
        with patch.object(
            self.ch_svc,
            "set_pov",
            wraps=self.ch_svc.set_pov,
        ) as set_pov_mock:
            set_pov_mock.return_value = {
                "applied": True,
                "pov": {"id": "k1", "title": "Karakas"},
                "warning": None,
            }
            resp = self.client.post("/api/chapters/c1/pov", json={"name": "Kiral"})
        assert resp.status_code == 200
        assert resp.json()["applied"] is True
        assert resp.json()["pov"] == {"id": "k1", "title": "Karakas"}
        set_pov_mock.assert_called_once_with("c1", "Kiral", owner="acct-1")

    def test_set_pov_reports_a_suggestion_without_applying(self) -> None:
        with patch.object(
            self.ch_svc,
            "set_pov",
            return_value={
                "applied": False,
                "pov": None,
                "warning": 'The pov "Kira" did not match; perhaps you meant "Karakas"',
            },
        ):
            resp = self.client.post("/api/chapters/c1/pov", json={"name": "Kira"})
        assert resp.status_code == 200
        assert resp.json()["applied"] is False
        assert resp.json()["warning"].endswith('perhaps you meant "Karakas"')

    def test_set_pov_unknown_chapter_is_404(self) -> None:
        resp = self.client.post("/api/chapters/ghost/pov", json={"name": "Karakas"})
        assert resp.status_code == 404

    def test_character_attributes_are_read_and_saved(self) -> None:
        stored = CharacterAttributes(first_name="Jael", nicknames=["Jay"], age=29, gender="female")
        saved = ChapterSaveResult(content="---\nfirst_name: Jael\n---\n", summary=MagicMock())
        with (
            patch.object(self.ch_svc, "character_attributes", create=True, return_value=stored),
            patch.object(self.ch_svc, "save_character_attributes", create=True, return_value=saved) as save,
        ):
            read = self.client.get("/api/chapters/k1/character")
            written = self.client.put("/api/chapters/k1/character", json=read.json())

        assert read.json() == {
            "first_name": "Jael",
            "middle_names": [],
            "surname": "",
            "nicknames": ["Jay"],
            "age": 29,
            "location": "",
            "gender": "female",
        }
        assert written.status_code == 200
        assert written.json() == {"content": saved.content}
        save.assert_called_once_with("k1", stored, owner="acct-1")

    def test_character_attributes_of_anything_else_are_404(self) -> None:
        with (
            patch.object(self.ch_svc, "character_attributes", create=True, return_value=None),
            patch.object(self.ch_svc, "save_character_attributes", create=True, return_value=None),
        ):
            assert self.client.get("/api/chapters/c1/character").status_code == 404
            assert self.client.put("/api/chapters/c1/character", json={}).status_code == 404

    @pytest.mark.parametrize("body", [{"age": -1}, {"age": "old"}, {"gender": "other"}])
    def test_invalid_character_attributes_are_422(self, body) -> None:
        assert self.client.put("/api/chapters/k1/character", json=body).status_code == 422

    def test_renumber_chapters(self) -> None:
        renames = [{"id": "c1", "old_title": "Ch 2", "new_title": "Ch 1"}]
        with patch.object(self.ch_svc, "renumber", wraps=self.ch_svc.renumber) as renumber_mock:
            renumber_mock.return_value = renames
            resp = self.client.post(
                "/api/chapters/renumber",
                json={"document_id": "d1"},
            )
        assert resp.status_code == 200
        assert resp.json()["renames"] == renames
        renumber_mock.assert_called_once_with("d1", owner="acct-1", start=1)

    def test_renumber_chapters_from_zero(self) -> None:
        with patch.object(self.ch_svc, "renumber", wraps=self.ch_svc.renumber) as renumber_mock:
            renumber_mock.return_value = []
            resp = self.client.post(
                "/api/chapters/renumber",
                json={"document_id": "d1", "start": 0},
            )
        assert resp.status_code == 200
        renumber_mock.assert_called_once_with("d1", owner="acct-1", start=0)

    def test_renumber_rejects_a_negative_start(self) -> None:
        resp = self.client.post(
            "/api/chapters/renumber",
            json={"document_id": "d1", "start": -1},
        )
        assert resp.status_code == 422

    def test_renumber_document_not_found(self) -> None:
        with patch.object(self.ch_svc, "renumber", return_value=None):
            resp = self.client.post(
                "/api/chapters/renumber",
                json={"document_id": "ghost"},
            )
        assert resp.status_code == 404

    def test_renumber_rejects_duplicate_title(self) -> None:
        with patch.object(self.ch_svc, "renumber", side_effect=DuplicateTitleError("Ch 1")):
            resp = self.client.post(
                "/api/chapters/renumber",
                json={"document_id": "d1"},
            )
        assert resp.status_code == 409

    def test_get_chapter_document(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        resp = self.client.get("/api/chapters/c1/document")
        assert resp.status_code == 200
        assert resp.json() == {"content": "# New\n", "summary": None, "warnings": []}

    def test_get_chapter_document_not_found(self) -> None:
        resp = self.client.get("/api/chapters/nonexistent/document")
        assert resp.status_code == 404

    def test_get_chapter_document_readonly_is_forwarded(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        resp = self.client.get("/api/chapters/c1/document", params={"readonly": "true"})
        assert resp.status_code == 200
        assert self.ch_svc._readonly_calls == [True]

    def test_put_chapter_document(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        resp = self.client.put("/api/chapters/c1/document", json={"content": "## Body\n"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["content"] == "## Body\n"
        assert data["summary"]["created"] is False
        assert data["summary"]["changed"] == 1
        assert data["summary"]["added"] == 0
        assert data["summary"]["deleted"] == 0
        assert data["warnings"] == ["The pov 'X' did not match any character chapter"]

    def test_put_chapter_document_not_found(self) -> None:
        resp = self.client.put("/api/chapters/nonexistent/document", json={"content": "x"})
        assert resp.status_code == 404

    def test_put_chapter_document_requires_content(self) -> None:
        self.ch_svc.create("c1", "Intro", "d1")
        resp = self.client.put("/api/chapters/c1/document", json={})
        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Paragraph routes
# ---------------------------------------------------------------------------


class TestParagraphRoutes:
    def setup_method(self) -> None:
        self.ch_svc = MockChapterService()
        self.para_svc = MockParagraphService()
        self.app = _build_app(ch_svc=self.ch_svc, para_svc=self.para_svc)
        self.client = TestClient(self.app)

    def test_list_paragraphs_empty(self) -> None:
        resp = self.client.get("/api/paragraphs", params={"chapter": "c1"})
        assert resp.status_code == 200
        assert resp.json() == []

    def test_get_paragraph_not_found(self) -> None:
        resp = self.client.get("/api/paragraphs/nonexistent")
        assert resp.status_code == 404

    def test_get_paragraph(self) -> None:
        s = _make_sentence("s1", "Hello world.")
        self.para_svc.create("p1", [s], "c1")
        resp = self.client.get("/api/paragraphs/p1")
        assert resp.status_code == 200
        data = resp.json()
        assert data["type"] == "paragraph"
        assert data["attrs"]["id"] == "p1"
        assert len(data["content"]) == 1

    def test_create_paragraph(self) -> None:
        resp = self.client.post(
            "/api/paragraphs",
            json={
                "attrs": {"id": "p1"},
                "content": [
                    {
                        "type": "sentence",
                        "attrs": {"id": "s1"},
                        "content": [{"type": "text", "text": "Hello."}],
                    }
                ],
                "relations": {"chapter_id": "c1"},
            },
        )
        assert resp.status_code == 200
        assert resp.json()["status"]["code"] == "ok"

    def test_update_paragraph(self) -> None:
        s = _make_sentence("s1", "Old.")
        self.para_svc.create("p1", [s], "c1")
        resp = self.client.put(
            "/api/paragraphs/p1",
            json={
                "attrs": {},
                "content": [
                    {
                        "type": "sentence",
                        "attrs": {"id": "s2"},
                        "content": [{"type": "text", "text": "New."}],
                    }
                ],
            },
        )
        assert resp.status_code == 200

    def test_update_paragraph_not_found(self) -> None:
        resp = self.client.put(
            "/api/paragraphs/nonexistent",
            json={
                "attrs": {},
                "content": [
                    {
                        "type": "sentence",
                        "attrs": {"id": "s1"},
                        "content": [{"type": "text", "text": "X"}],
                    }
                ],
            },
        )
        assert resp.status_code == 404

    def test_delete_paragraph(self) -> None:
        self.para_svc.create("p1", [], "c1")
        resp = self.client.delete("/api/paragraphs/p1")
        assert resp.status_code == 200

    def test_delete_paragraph_not_found(self) -> None:
        resp = self.client.delete("/api/paragraphs/nonexistent")
        assert resp.status_code == 404

    def test_create_paragraph_with_layout(self) -> None:
        resp = self.client.post(
            "/api/paragraphs",
            json={
                "attrs": {"id": "p1", "layout": {"kind": "quoted", "variant": "reading"}},
                "content": [
                    {
                        "type": "sentence",
                        "attrs": {"id": "s1"},
                        "content": [{"type": "text", "text": "Hi."}],
                    }
                ],
                "relations": {"chapter_id": "c1"},
            },
        )

        assert resp.status_code == 200
        p = self.para_svc._paragraphs["p1"]
        assert (p.layout_kind, p.layout_variant) == ("quoted", "reading")

    def test_update_paragraph_with_layout(self) -> None:
        self.para_svc.create("p1", [], "c1")
        resp = self.client.put(
            "/api/paragraphs/p1",
            json={
                "attrs": {"layout": {"kind": "quoted", "variant": "writing"}},
                "content": [
                    {
                        "type": "sentence",
                        "attrs": {"id": "s2"},
                        "content": [{"type": "text", "text": "New."}],
                    }
                ],
            },
        )

        assert resp.status_code == 200
        p = self.para_svc._paragraphs["p1"]
        assert (p.layout_kind, p.layout_variant) == ("quoted", "writing")

    def test_get_paragraph_returns_layout(self) -> None:
        p = _make_paragraph("p1")
        p.layout_kind = "quoted"
        p.layout_variant = "reading"
        self.para_svc._paragraphs["p1"] = p

        resp = self.client.get("/api/paragraphs/p1")

        assert resp.status_code == 200
        assert resp.json()["attrs"]["layout"] == {"kind": "quoted", "variant": "reading"}

    def test_create_paragraph_rejects_an_inconsistent_layout(self) -> None:
        resp = self.client.post(
            "/api/paragraphs",
            json={
                "attrs": {"id": "p1", "layout": {"kind": "normal", "variant": "reading"}},
                "content": [
                    {
                        "type": "sentence",
                        "attrs": {"id": "s1"},
                        "content": [{"type": "text", "text": "Hi."}],
                    }
                ],
                "relations": {"chapter_id": "c1"},
            },
        )

        assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Sentence routes
# ---------------------------------------------------------------------------


class TestSentenceRoutes:
    def setup_method(self) -> None:
        self.para_svc = MockParagraphService()
        self.sent_svc = MockSentenceService()
        self.app = _build_app(para_svc=self.para_svc, sent_svc=self.sent_svc)
        self.client = TestClient(self.app)

    def test_list_sentences_empty(self) -> None:
        resp = self.client.get("/api/sentences", params={"paragraph": "p1"})
        assert resp.status_code == 200
        assert resp.json() == []

    def test_get_sentence_not_found(self) -> None:
        resp = self.client.get("/api/sentences/nonexistent")
        assert resp.status_code == 404

    def test_get_sentence(self) -> None:
        self.sent_svc.create("s1", "Hello.", "p1")
        resp = self.client.get("/api/sentences/s1")
        assert resp.status_code == 200
        data = resp.json()
        assert data["type"] == "sentence"
        assert data["attrs"]["id"] == "s1"
        assert len(data["content"]) == 1
        assert data["content"][0]["text"] == "Hello."

    def test_create_sentence(self) -> None:
        resp = self.client.post(
            "/api/sentences",
            json={
                "attrs": {"id": "s1"},
                "content": [{"type": "text", "text": "First sentence."}],
                "relations": {"paragraph_id": "p1"},
            },
        )
        assert resp.status_code == 200
        assert resp.json()["status"]["code"] == "ok"

    def test_update_sentence(self) -> None:
        self.sent_svc.create("s1", "Old.", "p1")
        resp = self.client.put(
            "/api/sentences/s1",
            json={
                "attrs": {},
                "content": [{"type": "text", "text": "New."}],
            },
        )
        assert resp.status_code == 200

    def test_update_sentence_not_found(self) -> None:
        resp = self.client.put(
            "/api/sentences/nonexistent",
            json={"attrs": {}, "content": [{"type": "text", "text": "T"}]},
        )
        assert resp.status_code == 404

    def test_delete_sentence(self) -> None:
        self.sent_svc.create("s1", "T", "p1")
        resp = self.client.delete("/api/sentences/s1")
        assert resp.status_code == 200

    def test_delete_sentence_not_found(self) -> None:
        resp = self.client.delete("/api/sentences/nonexistent")
        assert resp.status_code == 404

    def test_create_sentence_passes_format_runs_to_the_service(self) -> None:
        resp = self.client.post(
            "/api/sentences",
            json={
                "attrs": {"id": "s1"},
                "content": [
                    {
                        "type": "text",
                        "text": "Hello",
                        "marks": [{"type": "format", "attrs": {"style": "italic"}}],
                    }
                ],
                "relations": {"paragraph_id": "p1"},
            },
        )

        assert resp.status_code == 200
        assert self.sent_svc._sentences["s1"].format_runs == [FormatRun(0, 5, style=Style.ITALIC)]

    def test_update_sentence_passes_format_runs_to_the_service(self) -> None:
        self.sent_svc.create("s1", "Old.", "p1")
        resp = self.client.put(
            "/api/sentences/s1",
            json={
                "attrs": {},
                "content": [
                    {
                        "type": "text",
                        "text": "New.",
                        "marks": [{"type": "format", "attrs": {"weight": "bold"}}],
                    }
                ],
            },
        )

        assert resp.status_code == 200
        assert self.sent_svc._sentences["s1"].format_runs == [FormatRun(0, 4, weight=Weight.BOLD)]

    def test_get_sentence_returns_formatting_marks(self) -> None:
        s = Sentence(id="s1", state=DataState.SYNC)
        s.tokens.append(Token(text="Hello", trailing_ws="", style=Style.ITALIC))
        s.dirty = False
        self.sent_svc._sentences["s1"] = s

        resp = self.client.get("/api/sentences/s1")

        assert resp.status_code == 200
        assert resp.json()["content"][0]["marks"][0]["attrs"]["style"] == "italic"

    def test_create_sentence_rejects_two_format_marks(self) -> None:
        resp = self.client.post(
            "/api/sentences",
            json={
                "attrs": {"id": "s1"},
                "content": [
                    {
                        "type": "text",
                        "text": "Hello",
                        "marks": [
                            {"type": "format", "attrs": {"style": "italic"}},
                            {"type": "format", "attrs": {"weight": "bold"}},
                        ],
                    }
                ],
                "relations": {"paragraph_id": "p1"},
            },
        )

        assert resp.status_code == 422
