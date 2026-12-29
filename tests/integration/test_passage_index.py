"""Integration test: the passage index is stored whole, and follows every edit of the text it describes."""

from __future__ import annotations

import json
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
from dockb.models.utils.dockb_collection import InsertionMode
from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.document_repository import DocumentRepository
from dockb.repositories.mentions_repository import MentionsRepository
from dockb.repositories.paragraph_repository import ParagraphRepository
from dockb.repositories.passage_repository import (
    DescribedParagraph,
    DescribedPassage,
    EmbeddedText,
    FoundParagraph,
    NearestParagraph,
    PassagePlace,
    PassageRepository,
)
from dockb.repositories.sentence_repository import SentenceRepository
from dockb.services.passage_index import PassageIndexer

pytestmark = pytest.mark.integration

OWNER = "acct-passages"
OTHER = "acct-passages-other"
PREFIX = "passage-test-"
VECTOR = [0.1, 0.2, 0.3]

_CLEANUP_CYPHER = """
MATCH (n) WHERE n.id STARTS WITH $prefix
OPTIONAL MATCH (x:Passage|ParagraphEmbedding)-[:PART_OF|COVERS]->(n)
OPTIONAL MATCH (detail:PassageDetail)-[:PART_OF]->(x)
DETACH DELETE detail, x, n
"""
_DELETE_LEFTOVERS_CYPHER = "MATCH (n:Passage|PassageDetail|ParagraphEmbedding) WHERE n.id IN $ids DETACH DELETE n"
_INDEX_IDS_CYPHER = """
MATCH (:Document {owner: $owner})<-[:PART_OF]-(:Chapter)<-[:PART_OF]-(x:Passage)
OPTIONAL MATCH (detail:PassageDetail)-[:PART_OF]->(x)
WITH collect(DISTINCT x.id) + collect(DISTINCT detail.id) AS passage_ids
OPTIONAL MATCH (:Document {owner: $owner})<-[:PART_OF]-(:Chapter)<-[:PART_OF]-(:Paragraph)<-[:PART_OF]-(e:ParagraphEmbedding)
WITH passage_ids, collect(DISTINCT e.id) AS embedding_ids
RETURN passage_ids + embedding_ids AS ids
"""
_PASSAGES_CYPHER = """
MATCH (:Document {owner: $owner})<-[:PART_OF]-(:Chapter)<-[:PART_OF]-(x:Passage)
RETURN x.summary AS summary, x.stale AS stale
"""


def _sentence(own_id: str, text: str) -> Sentence:
    sentence = Sentence(id=f"{PREFIX}s{own_id}", state=DataState.NEW)
    words = text.split()
    sentence.tokens[:] = [Token(id=f"{PREFIX}t{own_id}-{i}", text=word, trailing_ws=" ") for i, word in enumerate(words)]
    return sentence


class _Book:
    """Two chapters of four paragraphs. In each, one passage covers paragraphs 1 and 2, and another 3 and 4."""

    def __init__(self, session: Any) -> None:
        self.session = session
        self.passages = PassageRepository(session)
        self.document = Document(id=f"{PREFIX}d", title="Passage test", owner=OWNER, state=DataState.NEW)
        for c in "12":
            chapter = Chapter(id=f"{PREFIX}c{c}", title=f"Passages {c}", state=DataState.NEW)
            self.document.append_child(chapter)
            for p in "1234":
                chapter.append_child(self.new_paragraph(f"{c}{p}", f"text {c}{p}"))
        self.write(self.document, *self.document.chapters, *[p for c in self.document.chapters for p in c.paragraphs])

    @staticmethod
    def new_paragraph(own_id: str, text: str) -> Paragraph:
        """A paragraph of one sentence."""
        paragraph = Paragraph(id=f"{PREFIX}p{own_id}", state=DataState.NEW)
        paragraph.append_child(_sentence(own_id, text))
        return paragraph

    def chapter(self, number: int) -> Chapter:
        """The chapter counted from 1."""
        return self.document.chapters[number - 1]

    def paragraph(self, own_id: str) -> Paragraph:
        """The paragraph such as `12`, the second of the first chapter."""
        return next(p for c in self.document.chapters for p in c.paragraphs if p.id == f"{PREFIX}p{own_id}")

    def write(self, *models: DockbModel) -> None:
        """Persist *models*, and the sentences of the paragraphs among them, in one unit of work."""
        uow = UnitOfWork(
            repos={
                Document: DocumentRepository(self.session),
                Chapter: ChapterRepository(self.session),
                Paragraph: ParagraphRepository(self.session),
                Sentence: SentenceRepository(self.session),
            }
        )
        written = list(models)
        for model in models:
            if isinstance(model, Paragraph) and model.state is not DataState.DELETED:
                written += model.sentences
        for model in written:
            uow.register(model, **self._parent_ids(model))
        uow.commit()
        for model in written:
            model.state = DataState.SYNC

    @staticmethod
    def _parent_ids(model: DockbModel) -> dict[str, str]:
        if isinstance(model, Document):
            return {}
        key = {Chapter: "document_id", Paragraph: "chapter_id", Sentence: "paragraph_id"}[type(model)]
        parent = model.get_parent()
        ids = {key: parent.id if parent is not None else "", "owner": OWNER}
        if isinstance(model, Chapter) and isinstance(parent, Document):
            ids["index"] = str([chapter.id for chapter in parent.chapters].index(model.id))
        return ids

    def rewrite(self, own_id: str, text: str) -> None:
        """Save the paragraph with *text* as the editor does."""
        paragraph = self.paragraph(own_id)
        paragraph.delete_child(paragraph.sentences[0].id)
        paragraph.append_child(_sentence(f"{own_id}-new", text))
        paragraph.state = DataState.CHANGED
        self.write(paragraph)

    def describe(self, *own_ids: str, summary: str = "") -> DescribedPassage:
        """A passage of the paragraphs as the graph has them now."""
        texts = {p.id: p.text for c in "12" for p in self.passages.list_paragraphs(f"{PREFIX}c{c}", OWNER)}
        return DescribedPassage(
            summary=summary or "+".join(own_ids),
            meaning="a meaning",
            keywords=["loss", "travel"],
            model="test-model",
            embedding=VECTOR,
            details=[EmbeddedText("a cracked bell", VECTOR), EmbeddedText("a red coat", VECTOR)],
            paragraphs=[
                DescribedParagraph(f"{PREFIX}p{own}", texts[f"{PREFIX}p{own}"], VECTOR if texts[f"{PREFIX}p{own}"].strip() else None)
                for own in own_ids
            ],
        )

    def index(self) -> None:
        """Index both chapters whole."""
        for c in "12":
            assert (
                self.passages.add_passages(f"{PREFIX}c{c}", [self.describe(f"{c}1", f"{c}2"), self.describe(f"{c}3", f"{c}4")], OWNER) == 2
            )

    def stored(self) -> dict[str, bool]:
        """Each stored passage's summary, and whether it is stale."""
        return {row["summary"]: row["stale"] for row in self.session.run(_PASSAGES_CYPHER, {"owner": OWNER})}

    def index_ids(self) -> set[str]:
        """The ids of every index node that can be reached from the document."""
        return set(self.session.run(_INDEX_IDS_CYPHER, {"owner": OWNER}).single()["ids"])

    def existing(self, ids: set[str]) -> set[str]:
        """Which of *ids* are still in the graph, reachable or not."""
        cypher = "MATCH (n:Passage|PassageDetail|ParagraphEmbedding) WHERE n.id IN $ids RETURN n.id AS id"
        return {row["id"] for row in self.session.run(cypher, {"ids": list(ids)})}

    def embedded(self) -> set[str]:
        """The paragraphs that have an embedding."""
        cypher = "MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p:Paragraph) WHERE p.id STARTS WITH $prefix RETURN p.id AS id"
        return {row["id"].removeprefix(f"{PREFIX}p") for row in self.session.run(cypher, {"prefix": PREFIX})}

    def uncovered(self, chapter: int = 1) -> list[str]:
        """The paragraphs of the chapter that the index still lacks."""
        rows = self.passages.list_paragraphs(f"{PREFIX}c{chapter}", OWNER)
        return [row.id.removeprefix(f"{PREFIX}p") for row in rows if not row.covered]


@pytest.fixture(name="book")
def _book(neo4j_session: Any) -> Iterator[_Book]:
    neo4j_session.run(_CLEANUP_CYPHER, {"prefix": PREFIX}).consume()
    book = _Book(neo4j_session)
    book.index()
    ids = book.index_ids()
    yield book
    neo4j_session.run(_DELETE_LEFTOVERS_CYPHER, {"ids": list(ids)}).consume()
    neo4j_session.run(_CLEANUP_CYPHER, {"prefix": PREFIX}).consume()


_ALL = {"11+12": False, "13+14": False, "21+22": False, "23+24": False}
_EVERY_PARAGRAPH = {f"{c}{p}" for c in "12" for p in "1234"}


def test_a_passage_is_stored_with_its_details_paragraphs_and_embeddings(book: _Book) -> None:
    record = book.session.run(
        """
        MATCH (x:Passage {summary: '11+12'})-[:PART_OF]->(c:Chapter {id: $chapter_id})
        RETURN x.meaning AS meaning, x.keywords AS keywords, x.model AS model, x.embedding AS embedding,
          COLLECT { MATCH (x)-[:COVERS]->(p:Paragraph)-[r:PART_OF]->(c) RETURN p.id ORDER BY r.index } AS covers,
          COLLECT { MATCH (d:PassageDetail)-[:PART_OF]->(x) RETURN [d.text, size(d.embedding)] ORDER BY d.text } AS details,
          COLLECT { MATCH (x)-[:COVERS]->(p)<-[:PART_OF]-(e:ParagraphEmbedding) RETURN size(e.embedding) } AS sizes
        """,
        {"chapter_id": f"{PREFIX}c1"},
    ).single()

    assert (record["meaning"], record["keywords"], record["model"]) == ("a meaning", ["loss", "travel"], "test-model")
    assert record["covers"] == [f"{PREFIX}p11", f"{PREFIX}p12"]
    assert record["details"] == [["a cracked bell", 3], ["a red coat", 3]]
    assert record["sizes"] == [3, 3]
    assert record["embedding"] == pytest.approx(VECTOR)


def test_every_embedding_is_stored_as_4_byte_numbers(book: _Book) -> None:
    cypher = "MATCH (n:Passage|PassageDetail|ParagraphEmbedding) WHERE n.id IN $ids RETURN n.embedding[0] AS first"
    firsts = [row["first"] for row in book.session.run(cypher, {"ids": list(book.index_ids())})]

    assert len(firsts) == 4 + 8 + 8
    # 0.1 has no exact binary form, so the 4-byte number nearest to it is not the 8-byte one.
    assert all(first != 0.1 and first == pytest.approx(0.1) for first in firsts)


def test_paragraphs_are_listed_in_reading_order_with_their_text(book: _Book) -> None:
    rows = book.passages.list_paragraphs(f"{PREFIX}c1", OWNER)

    assert [(row.id.removeprefix(PREFIX), row.index, row.text, row.covered) for row in rows] == [
        (f"p1{n}", n - 1, f"text 1{n}", True) for n in range(1, 5)
    ]


def test_a_changed_paragraph_loses_its_embedding_and_outdates_only_its_passage(book: _Book) -> None:
    book.rewrite("12", "other words")

    assert book.stored() == {**_ALL, "11+12": True}
    assert book.embedded() == _EVERY_PARAGRAPH - {"12"}
    assert book.uncovered() == ["11", "12"]


def test_a_paragraph_saved_without_a_batch_is_outdated_too(book: _Book) -> None:
    paragraph = book.paragraph("12")
    paragraph.sentences[0].tokens[0].text = "other"
    paragraph.state = DataState.CHANGED

    ParagraphRepository(book.session).save(paragraph, chapter_id=f"{PREFIX}c1", owner=OWNER)

    assert book.stored() == {**_ALL, "11+12": True}
    assert book.embedded() == _EVERY_PARAGRAPH - {"12"}


def test_a_save_that_keeps_the_text_keeps_the_index(book: _Book) -> None:
    paragraph = book.paragraph("12")
    paragraph.manual_speakers = ["1:Mary@3fa2"]
    paragraph.state = book.chapter(1).state = book.document.state = DataState.CHANGED

    book.write(book.document, book.chapter(1), paragraph)

    assert book.stored() == _ALL
    assert book.embedded() == _EVERY_PARAGRAPH
    assert not book.uncovered()


@pytest.mark.parametrize("batched", [True, False])
def test_a_deleted_paragraph_outdates_its_passage_and_takes_its_embedding(book: _Book, batched: bool) -> None:
    before = book.index_ids()
    paragraph = book.paragraph("12")
    paragraph.state = DataState.DELETED

    if batched:
        book.write(paragraph)
    else:
        ParagraphRepository(book.session).save(paragraph, chapter_id="", owner=OWNER)

    assert book.stored() == {**_ALL, "11+12": True}
    assert len(before - book.existing(before)) == 1
    assert book.uncovered() == ["11"]


def test_a_chapter_that_loses_a_paragraph_outdates_its_passage_and_drops_the_embedding(book: _Book) -> None:
    before = book.index_ids()
    book.chapter(1).delete_child(f"{PREFIX}p11")
    book.chapter(1).state = DataState.CHANGED

    book.write(book.chapter(1))

    assert book.stored() == {**_ALL, "11+12": True}
    assert len(before - book.existing(before)) == 1


def test_a_paragraph_inserted_inside_a_passage_outdates_it(book: _Book) -> None:
    chapter = book.chapter(1)
    added = book.new_paragraph("1x", "an insertion")
    chapter.insert_child(added, InsertionMode.AFTER, after=f"{PREFIX}p11")
    chapter.state = DataState.CHANGED

    book.write(chapter, added)

    assert book.stored() == {**_ALL, "11+12": True}
    assert book.uncovered() == ["11", "1x", "12"]


def test_a_paragraph_inserted_between_two_passages_outdates_neither(book: _Book) -> None:
    chapter = book.chapter(1)
    added = book.new_paragraph("1x", "an insertion")
    chapter.insert_child(added, InsertionMode.AFTER, after=f"{PREFIX}p12")
    chapter.state = DataState.CHANGED

    book.write(chapter, added)

    assert book.stored() == _ALL
    assert book.uncovered() == ["1x"]


def test_a_paragraph_moved_to_another_chapter_outdates_its_passage_and_keeps_its_embedding(book: _Book) -> None:
    source, target = book.document.chapters
    target.append_child(source.paragraphs[0])
    source.state = target.state = DataState.CHANGED

    book.write(target, source)

    assert book.stored() == {**_ALL, "11+12": True}
    assert book.embedded() == _EVERY_PARAGRAPH
    assert (book.uncovered(1), book.uncovered(2)) == (["12"], ["11"])


def test_a_deleted_chapter_takes_its_whole_index(book: _Book) -> None:
    before = book.index_ids()
    book.chapter(1).state = DataState.DELETED

    book.write(book.chapter(1))

    assert book.stored() == {"21+22": False, "23+24": False}
    assert book.existing(before) == book.index_ids()
    assert len(book.index_ids()) == len(before) / 2


def test_a_document_that_loses_a_chapter_drops_only_that_chapters_index(book: _Book) -> None:
    before = book.index_ids()
    book.document.delete_child(f"{PREFIX}c1")
    book.document.state = DataState.CHANGED

    book.write(book.document)

    assert book.stored() == {"21+22": False, "23+24": False}
    assert book.existing(before) == book.index_ids()


def test_a_deleted_document_takes_its_whole_index(book: _Book) -> None:
    before = book.index_ids()
    book.document.state = DataState.DELETED

    book.write(book.document)

    assert not book.existing(before)


def test_text_changed_without_saving_its_paragraph_is_found_by_the_next_indexing(book: _Book) -> None:
    sentence = book.paragraph("12").sentences[0]
    sentence.tokens[0].text = "other"
    sentence.state = DataState.CHANGED

    book.write(sentence)

    assert book.uncovered() == ["11", "12"]


def test_describing_a_passage_again_replaces_the_outdated_one(book: _Book) -> None:
    before = book.index_ids()
    book.rewrite("12", "other words")

    assert book.passages.add_passages(f"{PREFIX}c1", [book.describe("11", "12", summary="again")], OWNER) == 1

    assert book.stored() == {"again": False, "13+14": False, "21+22": False, "23+24": False}
    assert not book.uncovered()
    assert len(book.index_ids()) == len(before)
    # The outdated passage, its two details, and both paragraphs' embeddings are gone.
    assert len(before - book.existing(before)) == 5


def test_an_answer_about_text_that_has_since_changed_is_dropped(book: _Book) -> None:
    book.rewrite("12", "other words")
    book.rewrite("13", "more words")
    answers = [book.describe("11", "12", summary="old"), book.describe("13", "14", summary="new")]
    paragraph = book.paragraph("12")
    paragraph.sentences[0].tokens[0].text = "changed meanwhile"
    paragraph.state = paragraph.sentences[0].state = DataState.CHANGED
    book.write(paragraph)

    assert book.passages.add_passages(f"{PREFIX}c1", answers, OWNER) == 1

    assert book.stored() == {"new": False, "21+22": False, "23+24": False}
    assert book.uncovered() == ["11", "12"]


def test_an_answer_for_paragraphs_that_no_longer_stand_together_is_dropped(book: _Book) -> None:
    book.rewrite("12", "other words")
    book.rewrite("13", "more words")

    assert book.passages.add_passages(f"{PREFIX}c1", [book.describe("11", "13")], OWNER) == 0


def test_an_answer_for_paragraphs_of_another_chapter_is_dropped(book: _Book) -> None:
    book.rewrite("12", "other words")

    assert book.passages.add_passages(f"{PREFIX}c2", [book.describe("11", "12")], OWNER) == 0


def test_a_paragraph_is_never_covered_twice(book: _Book) -> None:
    before = book.stored()
    assert book.passages.add_passages(f"{PREFIX}c1", [book.describe("12", "13", summary="overlap")], OWNER) == 0
    assert book.stored() == before

    book.rewrite("12", "other words")
    answers = [book.describe("11", "12", summary="first"), book.describe("12", summary="second")]
    assert book.passages.add_passages(f"{PREFIX}c1", answers, OWNER) == 1
    assert "second" not in book.stored()


def test_a_blank_paragraph_is_covered_without_an_embedding(book: _Book) -> None:
    book.rewrite("12", " ")

    assert book.passages.add_passages(f"{PREFIX}c1", [book.describe("11", "12")], OWNER) == 1
    assert book.embedded() == _EVERY_PARAGRAPH - {"12"}
    assert not book.uncovered()

    book.paragraph("12").state = DataState.CHANGED
    book.write(book.paragraph("12"))
    assert not book.uncovered()

    book.paragraph("12").append_child(_sentence("12-more", "words at last"))
    book.paragraph("12").state = DataState.CHANGED
    book.write(book.paragraph("12"))
    assert book.uncovered() == ["11", "12"]


def test_a_character_chapter_is_not_indexed(book: _Book) -> None:
    book.rewrite("12", "other words")
    answer = book.describe("11", "12")
    book.chapter(1).category = "Character"
    book.chapter(1).state = DataState.CHANGED
    book.write(book.chapter(1))

    assert not book.passages.list_paragraphs(f"{PREFIX}c1", OWNER)
    assert book.passages.add_passages(f"{PREFIX}c1", [answer], OWNER) == 0


def test_indexing_describes_only_what_an_edit_outdated(book: _Book, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "unused")
    questions = []

    def complete(question: str, **_: Any) -> str:
        questions.append(json.loads(question))
        passage = {"first": 1, "last": 2, "summary": "again", "meaning": "m", "keywords": ["k"], "details": ["d"]}
        return json.dumps({"passages": [passage]})

    indexer = PassageIndexer(
        passage_repo=book.passages,
        chapter_repo=ChapterRepository(book.session),
        mentions_repo=MentionsRepository(book.session),
        complete=complete,
        embed=lambda texts, _: [VECTOR for _ in texts],
    )
    book.rewrite("12", "other words")

    assert indexer.index_chapter(f"{PREFIX}c1", owner=OTHER) == 0
    assert not questions
    assert indexer.index_chapter(f"{PREFIX}c1", owner=OWNER) == 1
    assert indexer.index_chapter(f"{PREFIX}c1", owner=OWNER) == 0

    assert len(questions) == 1
    question = questions[0]
    assert [paragraph["text"] for paragraph in question["paragraphs"]] == ["text 11", "other words"]
    assert question["context_after"] == ["text 13", "text 14"]
    assert book.stored() == {"again": False, "13+14": False, "21+22": False, "23+24": False}
    assert book.embedded() == _EVERY_PARAGRAPH


def _towards(nearness: float) -> list[float]:
    """A unit vector whose similarity to the first axis grows with *nearness*."""
    return [nearness, (1 - nearness * nearness) ** 0.5, 0.0]


def _nearest(book: _Book, owner: str = OWNER) -> list[list[str]]:
    found = book.passages.nearest_passages(f"{PREFIX}d", [1.0, 0.0, 0.0], owner)
    return [[paragraph.id.removeprefix(f"{PREFIX}p") for paragraph in passage.paragraphs] for passage in found]


def _set_embedding(book: _Book, match: str, nearness: float) -> None:
    """Move the embeddings of the nodes *n* that *match* selects."""
    book.session.run(
        f"MATCH {match} CALL db.create.setNodeVectorProperty(n, 'embedding', $vector)",  # nosec B608
        {"vector": _towards(nearness), "prefix": PREFIX},
    ).consume()


_OWN = "(n:Passage {{summary: '{0}'}})-[:PART_OF]->(c:Chapter) WHERE c.id STARTS WITH $prefix WITH n"
_DETAIL = (
    "(n:PassageDetail {{text: 'a red coat'}})-[:PART_OF]->(:Passage {{summary: '{0}'}})-[:PART_OF]->(c:Chapter) "
    "WHERE c.id STARTS WITH $prefix WITH n"
)
_PARAGRAPH = "(n:ParagraphEmbedding)-[:PART_OF]->(p:Paragraph) WHERE p.id = $prefix + 'p{0}' WITH n"
_EVERYTHING = "(n:Passage|PassageDetail|ParagraphEmbedding)-[:PART_OF*1..3]->(d:Document) WHERE d.id = $prefix + 'd' WITH DISTINCT n"


def test_a_passage_scores_the_best_of_its_own_embedding_its_details_and_its_paragraphs(book: _Book) -> None:
    _set_embedding(book, _EVERYTHING, 0.0)
    _set_embedding(book, _PARAGRAPH.format("24"), 0.9)
    _set_embedding(book, _DETAIL.format("11+12"), 0.7)
    _set_embedding(book, _OWN.format("21+22"), 0.5)

    assert _nearest(book) == [["23", "24"], ["11", "12"], ["21", "22"], ["13", "14"]]


def test_a_stale_passage_is_left_out_and_its_unchanged_paragraphs_are_found_alone(book: _Book) -> None:
    _set_embedding(book, _EVERYTHING, 0.1)
    _set_embedding(book, _OWN.format("11+12"), 1.0)
    _set_embedding(book, _PARAGRAPH.format("11"), 0.9)
    book.rewrite("12", "other words")

    nearest = _nearest(book)

    assert nearest[0] == ["11"]
    assert sorted(nearest) == [["11"], ["13", "14"], ["21", "22"], ["23", "24"]]


def test_a_found_passage_has_its_chapter_and_its_text_in_reading_order(book: _Book) -> None:
    _set_embedding(book, _EVERYTHING, 0.0)
    _set_embedding(book, _OWN.format("23+24"), 1.0)

    best = book.passages.nearest_passages(f"{PREFIX}d", [1.0, 0.0, 0.0], OWNER)[0]

    assert (best.chapter_id, best.chapter_title, best.chapter_index) == (f"{PREFIX}c2", "Passages 2", 1)
    assert best.paragraphs == [FoundParagraph(f"{PREFIX}p23", 2, "text 23"), FoundParagraph(f"{PREFIX}p24", 3, "text 24")]


def test_at_most_ten_passages_are_found(book: _Book) -> None:
    for number in range(20, 40):
        paragraph = book.new_paragraph(f"1{number}", f"text 1{number}")
        book.chapter(1).append_child(paragraph)
        book.chapter(1).state = DataState.CHANGED
        book.write(book.chapter(1), paragraph)
    book.passages.add_passages(f"{PREFIX}c1", [book.describe(f"1{number}") for number in range(20, 40)], OWNER)

    assert len(_nearest(book)) == 10


def test_only_the_owners_indexed_book_is_searched(book: _Book) -> None:
    assert book.passages.is_indexed(f"{PREFIX}d", OWNER)
    assert not book.passages.is_indexed(f"{PREFIX}d", OTHER)
    assert not _nearest(book, OTHER)

    book.session.run("MATCH (n:ParagraphEmbedding) WHERE n.id IN $ids DETACH DELETE n", {"ids": list(book.index_ids())}).consume()
    book.session.run("MATCH (n:Passage) WHERE n.id IN $ids SET n.stale = true", {"ids": list(book.index_ids())}).consume()
    assert not book.passages.is_indexed(f"{PREFIX}d", OWNER)


def test_a_character_chapter_is_never_found(book: _Book) -> None:
    book.chapter(1).category = "Character"
    book.chapter(1).state = DataState.CHANGED
    book.write(book.chapter(1))

    assert sorted(_nearest(book)) == [["21", "22"], ["23", "24"]]


def _related(book: _Book, own_id: str, *, owner: str = OWNER, chapter: str = "") -> list[list[str]] | None:
    """The paragraphs of each passage related to the one at the paragraph, or None when no passage stands for it."""
    document_id = f"{PREFIX}d"
    place = book.passages.passage_at(document_id, f"{PREFIX}c{chapter or own_id[0]}", f"{PREFIX}p{own_id}", owner)
    if place is None:
        return None
    found = book.passages.related_passages(document_id, place.id, owner)
    return [[paragraph.id.removeprefix(f"{PREFIX}p") for paragraph in passage.paragraphs] for passage in found]


def test_related_passages_are_in_other_chapters_and_nearest_first_by_their_own_embeddings(book: _Book) -> None:
    _set_embedding(book, _EVERYTHING, 0.0)
    _set_embedding(book, _OWN.format("11+12"), 1.0)
    _set_embedding(book, _OWN.format("13+14"), 1.0)
    _set_embedding(book, _OWN.format("23+24"), 0.8)
    _set_embedding(book, _OWN.format("21+22"), 0.4)
    _set_embedding(book, _PARAGRAPH.format("21"), 1.0)
    _set_embedding(book, _DETAIL.format("21+22"), 1.0)

    assert _related(book, "12") == [["23", "24"], ["21", "22"]]


def test_each_related_passage_is_shown_by_its_paragraph_nearest_to_the_starting_passage(book: _Book) -> None:
    _set_embedding(book, _EVERYTHING, 0.0)
    _set_embedding(book, _OWN.format("11+12"), 1.0)
    _set_embedding(book, _OWN.format("21+22"), 0.9)
    _set_embedding(book, _PARAGRAPH.format("22"), 0.8)
    _set_embedding(book, _PARAGRAPH.format("23"), 0.3)
    place = book.passages.passage_at(f"{PREFIX}d", f"{PREFIX}c1", f"{PREFIX}p11", OWNER)
    assert place is not None

    assert book.passages.related_paragraphs(f"{PREFIX}d", place.id, OWNER) == [
        NearestParagraph(f"{PREFIX}c2", "Passages 2", f"{PREFIX}p22", ["text 22 "]),
        NearestParagraph(f"{PREFIX}c2", "Passages 2", f"{PREFIX}p23", ["text 23 "]),
    ]


def test_a_stale_passage_still_has_related_ones_but_is_not_one(book: _Book) -> None:
    book.rewrite("12", "other words")

    assert sorted(_related(book, "12") or []) == [["21", "22"], ["23", "24"]]
    assert _related(book, "21") == [["13", "14"]]


def test_a_paragraph_without_a_passage_uses_the_covered_one_before_it_or_else_after_it(book: _Book) -> None:
    for own_id, mode, after in (("1first", InsertionMode.FIRST, None), ("1middle", InsertionMode.AFTER, f"{PREFIX}p12")):
        paragraph = book.new_paragraph(own_id, "new words")
        book.chapter(1).insert_child(paragraph, mode, after=after)
        book.chapter(1).state = DataState.CHANGED
        book.write(book.chapter(1), paragraph)

    def passage_at(own_id: str) -> PassagePlace | None:
        return book.passages.passage_at(f"{PREFIX}d", f"{PREFIX}c1", f"{PREFIX}p{own_id}", OWNER)

    assert passage_at("1first") == passage_at("11")
    assert passage_at("1middle") == passage_at("12")
    assert passage_at("12") != passage_at("13")


def test_nothing_stands_for_a_paragraph_of_another_chapter_account_or_unindexed_chapter(book: _Book) -> None:
    assert _related(book, "11", chapter="2") is None
    assert _related(book, "11", owner=OTHER) is None

    place = book.passages.passage_at(f"{PREFIX}d", f"{PREFIX}c1", f"{PREFIX}p11", OWNER)
    assert place is not None and place.paragraph_ids == [f"{PREFIX}p11", f"{PREFIX}p12"]
    assert not book.passages.related_passages(f"{PREFIX}d", place.id, OTHER)
    assert not book.passages.related_paragraphs(f"{PREFIX}d", place.id, OTHER)

    book.session.run("MATCH (n:Passage)-[:PART_OF]->(:Chapter {id: $id}) DETACH DELETE n", {"id": f"{PREFIX}c1"}).consume()
    assert _related(book, "11") is None


def test_character_chapters_have_no_related_passages_and_are_not_one(book: _Book) -> None:
    book.chapter(1).category = "Character"
    book.chapter(1).state = DataState.CHANGED
    book.write(book.chapter(1))

    assert _related(book, "11") is None
    assert _related(book, "21") == []


def test_at_most_ten_related_passages_are_found(book: _Book) -> None:
    for number in range(20, 40):
        paragraph = book.new_paragraph(f"1{number}", f"text 1{number}")
        book.chapter(1).append_child(paragraph)
        book.chapter(1).state = DataState.CHANGED
        book.write(book.chapter(1), paragraph)
    book.passages.add_passages(f"{PREFIX}c1", [book.describe(f"1{number}") for number in range(20, 40)], OWNER)

    assert len(_related(book, "21") or []) == 10


def test_another_account_can_neither_read_nor_change_the_index(book: _Book) -> None:
    book.rewrite("12", "other words")
    answer = book.describe("11", "12", summary="intruder")
    before = (book.stored(), book.index_ids())

    assert not book.passages.list_paragraphs(f"{PREFIX}c1", OTHER)
    assert book.passages.add_passages(f"{PREFIX}c1", [answer], OTHER) == 0

    paragraph = book.new_paragraph("13", "stolen")
    chapter = Chapter(id=f"{PREFIX}c1", title="Passages 1")
    paragraphs, chapters = ParagraphRepository(book.session), ChapterRepository(book.session)
    for state in (DataState.CHANGED, DataState.DELETED):
        paragraph.state = chapter.state = state
        paragraphs.save(paragraph, chapter_id=chapter.id, owner=OTHER)
        paragraphs.save_many([(paragraph, {"chapter_id": chapter.id, "owner": OTHER})])
        chapters.save(chapter, document_id=f"{PREFIX}d", owner=OTHER)
    DocumentRepository(book.session).save(Document(id=f"{PREFIX}d", title="Passage test", owner=OTHER, state=DataState.DELETED))

    assert (book.stored(), book.index_ids()) == before
