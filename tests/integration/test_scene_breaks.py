"""Integration test: a chapter's scene breaks are kept in Neo4j, moved, removed and deleted with it."""

import pytest

from dockb.infrastructure.neo4j.unit_of_work import UnitOfWork
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import SceneBreak
from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.document_repository import DocumentRepository
from dockb.repositories.paragraph_repository import ParagraphRepository

pytestmark = pytest.mark.integration

ACCOUNT = "acct-scene-breaks"

_CLEANUP_CYPHER = """
MATCH (d:Document {id: $id})
OPTIONAL MATCH (c:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(c)
OPTIONAL MATCH (sb:SceneBreak)-[:PART_OF]->(c)
DETACH DELETE d, c, p, sb
"""

_COUNT_BREAKS_CYPHER = "MATCH (sb:SceneBreak {id: $id}) RETURN count(sb) AS n"


def _save(neo4j_session, document: Document, chapter: Chapter) -> None:
    repos = {
        Document: DocumentRepository(neo4j_session),
        Chapter: ChapterRepository(neo4j_session),
        Paragraph: ParagraphRepository(neo4j_session),
    }
    uow = UnitOfWork(repos=repos)
    if document.state != DataState.SYNC:
        uow.register(document)
    uow.register(chapter, document_id=document.id, owner=ACCOUNT)
    uow.commit()


def test_scene_breaks_round_trip(neo4j_session):
    document = Document(owner=ACCOUNT, state=DataState.NEW)
    chapter = Chapter(title="Breaks", state=DataState.NEW)
    document.append_child(chapter)
    for paragraph_id in ("sb-p1", "sb-p2", "sb-p3"):
        chapter.paragraphs.append(Paragraph(id=paragraph_id, state=DataState.NEW))
    chapter.scene_breaks = [SceneBreak(id="sb-1", before_paragraph_id="sb-p2")]
    try:
        _save(neo4j_session, document, chapter)
        repo = ChapterRepository(neo4j_session)
        loaded = repo.load(chapter.id, ACCOUNT)
        assert loaded is not None
        assert loaded.scene_breaks == [SceneBreak(id="sb-1", before_paragraph_id="sb-p2")]
        assert [paragraph.id for paragraph in loaded.paragraphs] == ["sb-p1", "sb-p2", "sb-p3"]

        document.state = DataState.SYNC
        chapter.state = DataState.CHANGED
        chapter.scene_breaks = [SceneBreak(id="sb-1", before_paragraph_id="sb-p3"), SceneBreak(id="sb-2", before_paragraph_id="sb-p2")]
        _save(neo4j_session, document, chapter)
        moved = repo.load(chapter.id, ACCOUNT)
        assert moved is not None
        assert sorted(moved.scene_breaks, key=lambda scene: scene.id) == chapter.scene_breaks

        chapter.scene_breaks = [SceneBreak(id="sb-2", before_paragraph_id="sb-p2")]
        _save(neo4j_session, document, chapter)
        assert neo4j_session.run(_COUNT_BREAKS_CYPHER, {"id": "sb-1"}).single()["n"] == 0

        loaded_document = DocumentRepository(neo4j_session).load(document.id, ACCOUNT)
        assert loaded_document is not None
        assert loaded_document.chapters[0].scene_breaks == [SceneBreak(id="sb-2", before_paragraph_id="sb-p2")]

        chapter.state = DataState.DELETED
        _save(neo4j_session, document, chapter)
        assert neo4j_session.run(_COUNT_BREAKS_CYPHER, {"id": "sb-2"}).single()["n"] == 0
    finally:
        neo4j_session.run(_CLEANUP_CYPHER, {"id": document.id})
