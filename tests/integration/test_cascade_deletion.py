"""Integration test: removing a node leaves nothing of it behind, however the removal is written."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from dockb.infrastructure.neo4j.unit_of_work import UnitOfWork
from dockb.models.base import DataState, DockbModel
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.document_repository import DocumentRepository
from dockb.repositories.paragraph_repository import ParagraphRepository
from dockb.repositories.sentence_repository import SentenceRepository

pytestmark = pytest.mark.integration

OWNER = "acct-cascade"
PREFIX = "cascade-test-"

_CLEANUP_CYPHER = "MATCH (n) WHERE n.id STARTS WITH $prefix DETACH DELETE n"
_IDS_CYPHER = "MATCH (n) WHERE n.id STARTS WITH $prefix RETURN n.id AS id"


class _Graph:
    """A document of two chapters, each of two paragraphs of two two-word sentences and an utterance."""

    def __init__(self, session: Any) -> None:
        self.session = session
        self.document = Document(id=f"{PREFIX}d", title="Cascade test", owner=OWNER, state=DataState.NEW)
        for c in "12":
            chapter = Chapter(id=f"{PREFIX}c{c}", title=f"Cascade {c}", state=DataState.NEW)
            self.document.append_child(chapter)
            for p in "12":
                paragraph = Paragraph(id=f"{PREFIX}p{c}{p}", state=DataState.NEW)
                chapter.append_child(paragraph)
                for s in "12":
                    sentence = Sentence(id=f"{PREFIX}s{c}{p}{s}", state=DataState.NEW)
                    sentence.tokens[:] = [Token(id=f"{PREFIX}t{c}{p}{s}{t}", text=f"word{t}") for t in "12"]
                    paragraph.append_child(sentence)
        chapters = list(self.document.chapters)
        paragraphs = [p for c in chapters for p in c.paragraphs]
        self.write(self.document, *chapters, *paragraphs, *[s for p in paragraphs for s in p.sentences])
        for paragraph in paragraphs:
            session.run(
                "MATCH (p:Paragraph {id: $id}) CREATE (:Utterance {id: $utterance_id})-[:PART_OF]->(p)",
                {"id": paragraph.id, "utterance_id": paragraph.id.replace("-p", "-u")},
            ).consume()

    def write(self, *models: DockbModel) -> None:
        """Persist *models* in one unit of work, as a save does."""
        uow = UnitOfWork(
            repos={
                Document: DocumentRepository(self.session),
                Chapter: ChapterRepository(self.session),
                Paragraph: ParagraphRepository(self.session),
                Sentence: SentenceRepository(self.session),
            }
        )
        for model in models:
            uow.register(model, **self._parent_ids(model))
        uow.commit()
        for model in models:
            model.state = DataState.SYNC

    @staticmethod
    def _parent_ids(model: DockbModel) -> dict[str, str]:
        if isinstance(model, Document):
            return {}
        key = {Chapter: "document_id", Paragraph: "chapter_id", Sentence: "paragraph_id"}[type(model)]
        own = model.id.removeprefix(PREFIX)
        parent = model.get_parent()
        fallback = {Chapter: "d", Paragraph: f"c{own[1:-1]}", Sentence: f"p{own[1:-1]}"}[type(model)]
        return {key: parent.id if parent is not None else f"{PREFIX}{fallback}", "owner": OWNER}

    def ids(self) -> set[str]:
        """The test nodes in the graph, by what follows the prefix."""
        return {record["id"].removeprefix(PREFIX) for record in self.session.run(_IDS_CYPHER, {"prefix": PREFIX})}


@pytest.fixture(name="graph")
def _graph(neo4j_session: Any) -> Iterator[_Graph]:
    neo4j_session.run(_CLEANUP_CYPHER, {"prefix": PREFIX}).consume()
    yield _Graph(neo4j_session)
    neo4j_session.run(_CLEANUP_CYPHER, {"prefix": PREFIX}).consume()


def _below(ids: set[str], place: str) -> set[str]:
    """The nodes at and below *place*, such as `11` for the first chapter's first paragraph."""
    return {node_id for node_id in ids if node_id[1:].startswith(place)}


def test_the_graph_starts_whole(graph: _Graph) -> None:
    assert len(graph.ids()) == 1 + 2 + 4 + 4 + 8 + 16


def test_a_deleted_sentence_takes_its_tokens(graph: _Graph) -> None:
    before = graph.ids()
    sentence = graph.document.chapters[0].paragraphs[0].sentences[0]
    sentence.state = DataState.DELETED

    graph.write(sentence)

    assert graph.ids() == before - {"s111", "t1111", "t1112"}


def test_a_deleted_paragraph_takes_everything_below_it(graph: _Graph) -> None:
    before = graph.ids()
    paragraph = graph.document.chapters[0].paragraphs[0]
    paragraph.state = DataState.DELETED

    graph.write(paragraph)

    assert graph.ids() == before - _below(before, "11")


def test_deleting_one_node_without_a_batch_takes_everything_below_it(graph: _Graph) -> None:
    before = graph.ids()
    paragraph, sentence = graph.document.chapters[0].paragraphs[0], graph.document.chapters[1].paragraphs[0].sentences[0]
    paragraph.state = sentence.state = DataState.DELETED

    ParagraphRepository(graph.session).save(paragraph, chapter_id="", owner=OWNER)
    SentenceRepository(graph.session).save(sentence, paragraph_id="", owner=OWNER)

    assert graph.ids() == before - _below(before, "11") - {"s211", "t2111", "t2112"}


@pytest.mark.parametrize("batched", [True, False])
def test_a_rewritten_paragraph_drops_its_old_sentences_with_their_tokens(graph: _Graph, batched: bool) -> None:
    before = graph.ids()
    paragraph = graph.document.chapters[0].paragraphs[0]
    paragraph.delete_child(f"{PREFIX}s111")
    paragraph.state = DataState.CHANGED

    if batched:
        graph.write(paragraph)
    else:
        ParagraphRepository(graph.session).save(paragraph, chapter_id=f"{PREFIX}c1", owner=OWNER)

    assert graph.ids() == before - {"s111", "t1111", "t1112"}


def test_a_chapter_that_loses_a_paragraph_drops_everything_below_it(graph: _Graph) -> None:
    before = graph.ids()
    chapter = graph.document.chapters[0]
    chapter.delete_child(f"{PREFIX}p11")
    chapter.state = DataState.CHANGED

    graph.write(chapter)

    assert graph.ids() == before - _below(before, "11")


def test_a_document_that_loses_a_chapter_drops_everything_below_it(graph: _Graph) -> None:
    before = graph.ids()
    graph.document.delete_child(f"{PREFIX}c1")
    graph.document.state = DataState.CHANGED

    graph.write(graph.document)

    assert graph.ids() == before - _below(before, "1")


def test_a_sentence_moved_to_another_paragraph_keeps_its_tokens_and_place(graph: _Graph) -> None:
    before = graph.ids()
    source, target = graph.document.chapters[0].paragraphs
    moved = source.sentences[0]
    target.append_child(moved)
    source.state = target.state = DataState.CHANGED

    graph.write(source, target)

    assert graph.ids() == before
    places = graph.session.run("MATCH (s:Sentence {id: $id})-[r:PART_OF]->(p) RETURN p.id AS paragraph, r.index AS index", {"id": moved.id})
    assert [(place["paragraph"], place["index"]) for place in places] == [(target.id, 2)]


def test_a_paragraph_already_moved_to_another_chapter_keeps_everything_below_it(graph: _Graph) -> None:
    before = graph.ids()
    source, target = graph.document.chapters
    target.append_child(source.paragraphs[0])
    source.state = target.state = DataState.CHANGED

    graph.write(target, source)

    assert graph.ids() == before
