"""Repository for the passage index, which `services/README_passage_search.md` specifies."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from dockb.infrastructure.neo4j.retry import retry_transient_errors
from dockb.infrastructure.neo4j.session_like import SessionLike
from dockb.repositories.passage_invalidation import BLANK_TEXT_HASH, passage_text_hash

# How many passages one search finds.
MOST_FOUND = 10

# The text of each sentence of the paragraph `p`, in reading order.
_SENTENCES_CYPHER = """COLLECT {
    MATCH (s:Sentence)-[rs:PART_OF]->(p)
    RETURN reduce(text = '', part IN COLLECT {
      MATCH (t:Token)-[rt:PART_OF]->(s)
      RETURN coalesce(t.text, '') + coalesce(t.trailing_ws, '') ORDER BY rt.index
    } | text + part) ORDER BY rs.index
  }"""

_CHAPTER_PARAGRAPHS_CYPHER = f"""
MATCH (p:Paragraph)-[rp:PART_OF]->(c:Chapter {{id: $chapter_id}})-[:PART_OF]->(:Document {{owner: $owner}})
WHERE coalesce(c.category, 'Chapter') <> 'Character'
RETURN p.id AS id, rp.index AS index,
  {_SENTENCES_CYPHER} AS sentences,
  head(COLLECT {{ MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p) RETURN e.text_hash }}) AS text_hash,
  head(COLLECT {{ MATCH (x:Passage {{stale: false}})-[:COVERS]->(p) RETURN x.id }}) AS passage_id
ORDER BY index
"""

_IS_INDEXED_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
RETURN EXISTS {
  MATCH (:Passage {stale: false})-[:PART_OF]->(c:Chapter)-[:PART_OF]->(d) WHERE coalesce(c.category, 'Chapter') <> 'Character'
} OR EXISTS {
  MATCH (:ParagraphEmbedding)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(c:Chapter)-[:PART_OF]->(d)
  WHERE coalesce(c.category, 'Chapter') <> 'Character'
} AS indexed
"""

# The text of the found `paragraphs` of the chapter `c`, for each row that a search has scored.
_FOUND_PASSAGES_CYPHER = f"""
RETURN c.id AS chapter_id, c.title AS chapter_title, chapter_index,
  COLLECT {{
    UNWIND paragraphs AS p
    MATCH (p)-[rp:PART_OF]->(c)
    RETURN {{id: p.id, index: rp.index, sentences: {_SENTENCES_CYPHER}}} ORDER BY rp.index
  }} AS paragraphs
ORDER BY score DESC, chapter_index
"""

# A paragraph that no current passage covers is found by itself.
_NEAREST_PASSAGES_CYPHER = f"""
MATCH (c:Chapter)-[rc:PART_OF]->(:Document {{id: $document_id, owner: $owner}})
WHERE coalesce(c.category, 'Chapter') <> 'Character'
CALL (c) {{
  MATCH (x:Passage {{stale: false}})-[:PART_OF]->(c)
  UNWIND [x.embedding]
    + COLLECT {{ MATCH (detail:PassageDetail)-[:PART_OF]->(x) RETURN detail.embedding }}
    + COLLECT {{ MATCH (x)-[:COVERS]->(:Paragraph)<-[:PART_OF]-(e:ParagraphEmbedding) RETURN e.embedding }} AS embedding
  WITH x, max(vector.similarity.cosine(embedding, $embedding)) AS score
  RETURN COLLECT {{ MATCH (x)-[:COVERS]->(p:Paragraph) RETURN p }} AS paragraphs, score
UNION ALL
  MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p:Paragraph)-[:PART_OF]->(c)
  WHERE NOT EXISTS {{ (:Passage {{stale: false}})-[:COVERS]->(p) }}
  RETURN [p] AS paragraphs, vector.similarity.cosine(e.embedding, $embedding) AS score
}}
WITH c, rc.index AS chapter_index, paragraphs, score ORDER BY score DESC, chapter_index LIMIT {MOST_FOUND}
{_FOUND_PASSAGES_CYPHER}"""

# A paragraph that no passage covers takes the nearest covered one before it, or else after it.
_PASSAGE_AT_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})-[at:PART_OF]->(c:Chapter {id: $chapter_id})
MATCH (c)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE coalesce(c.category, 'Chapter') <> 'Character'
MATCH (x:Passage)-[:COVERS]->(:Paragraph)-[covered:PART_OF]->(c)
WITH x, c, covered.index > at.index AS is_after, abs(covered.index - at.index) AS distance ORDER BY is_after, distance, x.stale LIMIT 1
RETURN x.id AS id, COLLECT { MATCH (x)-[:COVERS]->(near:Paragraph)-[r:PART_OF]->(c) RETURN near.id ORDER BY r.index } AS paragraph_ids
"""

_NEAREST_TO_PASSAGE_CYPHER = f"""
MATCH (origin:Passage {{id: $passage_id}})-[:PART_OF]->(own:Chapter)-[:PART_OF]->(d:Document {{id: $document_id, owner: $owner}})
MATCH (x:Passage {{stale: false}})-[:PART_OF]->(c:Chapter)-[rc:PART_OF]->(d)
WHERE c <> own AND coalesce(c.category, 'Chapter') <> 'Character'
WITH origin, x, c, rc.index AS chapter_index, vector.similarity.cosine(x.embedding, origin.embedding) AS score
ORDER BY score DESC, chapter_index LIMIT {MOST_FOUND}
"""

_RELATED_PARAGRAPHS_CYPHER = f"""{_NEAREST_TO_PASSAGE_CYPHER}
WITH c, chapter_index, score, head(COLLECT {{
  MATCH (x)-[:COVERS]->(p:Paragraph)<-[:PART_OF]-(e:ParagraphEmbedding)
  RETURN p ORDER BY vector.similarity.cosine(e.embedding, origin.embedding) DESC LIMIT 1
}}) AS p
WHERE p IS NOT NULL
RETURN c.id AS chapter_id, c.title AS chapter_title, p.id AS paragraph_id, {_SENTENCES_CYPHER} AS sentences
ORDER BY score DESC, chapter_index
"""

_RELATED_PASSAGES_CYPHER = f"""{_NEAREST_TO_PASSAGE_CYPHER}
WITH c, chapter_index, score, COLLECT {{ MATCH (x)-[:COVERS]->(p:Paragraph) RETURN p }} AS paragraphs
{_FOUND_PASSAGES_CYPHER}
"""

_DELETE_OUTDATED_CYPHER = """
MATCH (x:Passage)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
WHERE NOT x.id IN $current_ids
OPTIONAL MATCH (detail:PassageDetail)-[:PART_OF]->(x)
DETACH DELETE detail, x
"""

# `db.create.setNodeVectorProperty` stores 4-byte numbers, where SET would store 8-byte ones.
_ADD_PASSAGES_CYPHER = """
UNWIND $passages AS row
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
CREATE (x:Passage {id: row.id, summary: row.summary, meaning: row.meaning, keywords: row.keywords, model: row.model, stale: false})
CREATE (x)-[:PART_OF]->(c)
WITH c, x, row
CALL db.create.setNodeVectorProperty(x, 'embedding', row.embedding)
UNWIND row.paragraph_ids AS paragraph_id
MATCH (p:Paragraph {id: paragraph_id})-[:PART_OF]->(c)
CREATE (x)-[:COVERS]->(p)
"""

_ADD_DETAILS_CYPHER = """
UNWIND $details AS row
MATCH (x:Passage {id: row.passage_id})-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
CREATE (detail:PassageDetail {id: row.id, text: row.text})-[:PART_OF]->(x)
WITH detail, row
CALL db.create.setNodeVectorProperty(detail, 'embedding', row.embedding)
"""

_REMOVE_REPLACED_EMBEDDINGS_CYPHER = """
MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
WHERE p.id IN $paragraph_ids
DETACH DELETE e
"""

_ADD_PARAGRAPH_EMBEDDINGS_CYPHER = """
UNWIND $embeddings AS row
MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
CREATE (e:ParagraphEmbedding {id: row.id, text_hash: row.text_hash})-[:PART_OF]->(p)
WITH e, row
CALL db.create.setNodeVectorProperty(e, 'embedding', row.embedding)
"""


@dataclass(frozen=True)
class ChapterParagraph:
    """A paragraph as it stands in its chapter, and whether a current passage covers it."""

    id: str
    index: int
    text: str
    covered: bool


@dataclass(frozen=True)
class EmbeddedText:
    """A text and its embedding."""

    text: str
    embedding: list[float]


@dataclass(frozen=True)
class DescribedParagraph:
    """A paragraph with the text that was described. A blank one has no embedding."""

    id: str
    text: str
    embedding: list[float] | None


@dataclass(frozen=True)
class DescribedPassage:  # pylint: disable=too-many-instance-attributes
    """A model's description of consecutive paragraphs, with its embeddings."""

    summary: str
    meaning: str
    keywords: list[str]
    model: str
    embedding: list[float]
    details: list[EmbeddedText]
    paragraphs: list[DescribedParagraph]


@dataclass(frozen=True)
class FoundParagraph:
    """A paragraph of a found passage, with its position in its chapter."""

    id: str
    index: int
    text: str


@dataclass(frozen=True)
class FoundPassage:
    """The paragraphs of a passage that a search found, in reading order, and the chapter they are in."""

    chapter_id: str
    chapter_title: str
    chapter_index: int
    paragraphs: list[FoundParagraph]


@dataclass(frozen=True)
class PassagePlace:
    """The passage that stands for a paragraph, and the paragraphs it covers in reading order."""

    id: str
    paragraph_ids: list[str]


@dataclass(frozen=True)
class NearestParagraph:
    """The one paragraph that shows what a related passage is about."""

    chapter_id: str
    chapter_title: str
    paragraph_id: str
    sentences: list[str]


def _joined(sentences: Iterable[str]) -> str:
    return " ".join(" ".join(sentence.split()) for sentence in sentences).strip()


def _are_consecutive(positions: Sequence[int]) -> bool:
    return max(positions) - min(positions) + 1 == len(set(positions)) == len(positions)


class _IndexedChapter:
    """A chapter's text and passages at one moment."""

    def __init__(self, records: Iterable[Any]) -> None:
        rows = list(records)
        self._positions = {str(row["id"]): position for position, row in enumerate(rows)}
        self._texts = [_joined(row["sentences"]) for row in rows]
        passages: dict[str, list[int]] = {}
        for position, row in enumerate(rows):
            if row["passage_id"] is not None:
                passages.setdefault(str(row["passage_id"]), []).append(position)
        embedded_as = [row["text_hash"] or BLANK_TEXT_HASH for row in rows]
        self.current_passage_ids = [
            passage_id
            for passage_id, positions in passages.items()
            if _are_consecutive(positions) and all(embedded_as[i] == passage_text_hash(self._texts[i]) for i in positions)
        ]
        self._covered = {position for passage_id in self.current_passage_ids for position in passages[passage_id]}

    def paragraphs(self) -> list[ChapterParagraph]:
        """The paragraphs in reading order."""
        return [ChapterParagraph(id, i, self._texts[i], i in self._covered) for id, i in self._positions.items()]

    def accept(self, passages: list[DescribedPassage]) -> list[DescribedPassage]:
        """The *passages* that describe this text, without those that overlap a current or an earlier one."""
        accepted = []
        for passage in passages:
            positions = [self._positions[p.id] for p in passage.paragraphs if p.id in self._positions]
            if (
                positions
                and len(positions) == len(passage.paragraphs)
                and _are_consecutive(positions)
                and not self._covered.intersection(positions)
                and all(passage_text_hash(p.text) == passage_text_hash(self._texts[self._positions[p.id]]) for p in passage.paragraphs)
            ):
                self._covered.update(positions)
                accepted.append(passage)
        return accepted


class PassageRepository:
    """Reads what a chapter's index still lacks, writes its passages, and finds them by meaning."""

    def __init__(self, session: SessionLike) -> None:
        self._session = session

    def list_paragraphs(self, chapter_id: str, owner: str) -> list[ChapterParagraph]:
        """*owner*'s chapter in reading order, or nothing for a character chapter or one that is not theirs."""
        return self._read(self._session, chapter_id, owner).paragraphs()

    def is_indexed(self, document_id: str, owner: str) -> bool:
        """Whether a search of *owner*'s document could find anything."""
        records = list(self._session.run(_IS_INDEXED_CYPHER, {"document_id": document_id, "owner": owner}))
        return bool(records and records[0]["indexed"])

    def nearest_passages(self, document_id: str, embedding: list[float], owner: str) -> list[FoundPassage]:
        """The passages of *owner*'s document nearest in meaning to *embedding*, best first, ``MOST_FOUND`` at most."""
        return self._found(_NEAREST_PASSAGES_CYPHER, {"document_id": document_id, "embedding": embedding, "owner": owner})

    def passage_at(self, document_id: str, chapter_id: str, paragraph_id: str, owner: str) -> PassagePlace | None:
        """The passage that stands for a paragraph of *owner*'s chapter, current or stale."""
        scope = {"document_id": document_id, "chapter_id": chapter_id, "paragraph_id": paragraph_id, "owner": owner}
        records = list(self._session.run(_PASSAGE_AT_CYPHER, scope))
        return PassagePlace(str(records[0]["id"]), list(records[0]["paragraph_ids"])) if records else None

    def related_passages(self, document_id: str, passage_id: str, owner: str) -> list[FoundPassage]:
        """The passages in *owner*'s other chapters nearest in meaning to the passage, nearest first, ``MOST_FOUND`` at most."""
        return self._found(_RELATED_PASSAGES_CYPHER, {"document_id": document_id, "passage_id": passage_id, "owner": owner})

    def related_paragraphs(self, document_id: str, passage_id: str, owner: str) -> list[NearestParagraph]:
        """For each related passage, nearest first, its paragraph nearest in meaning to the passage they are related to."""
        parameters = {"document_id": document_id, "passage_id": passage_id, "owner": owner}
        return [
            NearestParagraph(str(row["chapter_id"]), row["chapter_title"] or "", str(row["paragraph_id"]), list(row["sentences"]))
            for row in self._session.run(_RELATED_PARAGRAPHS_CYPHER, parameters)
        ]

    def _found(self, cypher: str, parameters: dict[str, Any]) -> list[FoundPassage]:
        return [
            FoundPassage(
                chapter_id=str(row["chapter_id"]),
                chapter_title=row["chapter_title"] or "",
                chapter_index=row["chapter_index"],
                paragraphs=[FoundParagraph(str(p["id"]), p["index"], _joined(p["sentences"])) for p in row["paragraphs"]],
            )
            for row in self._session.run(cypher, parameters)
        ]

    def add_passages(self, chapter_id: str, passages: list[DescribedPassage], owner: str) -> int:
        """Store the *passages* that still match the chapter, delete its outdated ones, and count the stored."""

        def check_then_write() -> int:
            with self._session.begin_transaction(metadata={"owner": owner}) as tx:
                chapter = self._read(tx, chapter_id, owner)
                accepted = chapter.accept(passages)
                if accepted:
                    scope = {"chapter_id": chapter_id, "owner": owner}
                    tx.run(_DELETE_OUTDATED_CYPHER, {**scope, "current_ids": chapter.current_passage_ids})
                    self._write(tx, scope, accepted)
                return len(accepted)

        return retry_transient_errors(check_then_write)

    @staticmethod
    def _read(session: SessionLike, chapter_id: str, owner: str) -> _IndexedChapter:
        return _IndexedChapter(session.run(_CHAPTER_PARAGRAPHS_CYPHER, {"chapter_id": chapter_id, "owner": owner}))

    @staticmethod
    def _write(session: SessionLike, scope: dict[str, str], passages: list[DescribedPassage]) -> None:
        identified = [(str(uuid.uuid4()), passage) for passage in passages]
        paragraphs = [paragraph for passage in passages for paragraph in passage.paragraphs]
        passage_rows = [
            {
                "id": passage_id,
                "summary": passage.summary,
                "meaning": passage.meaning,
                "keywords": passage.keywords,
                "model": passage.model,
                "embedding": passage.embedding,
                "paragraph_ids": [paragraph.id for paragraph in passage.paragraphs],
            }
            for passage_id, passage in identified
        ]
        detail_rows = [
            {"id": str(uuid.uuid4()), "passage_id": passage_id, "text": detail.text, "embedding": detail.embedding}
            for passage_id, passage in identified
            for detail in passage.details
        ]
        embedding_rows = [
            {
                "id": str(uuid.uuid4()),
                "paragraph_id": paragraph.id,
                "text_hash": passage_text_hash(paragraph.text),
                "embedding": paragraph.embedding,
            }
            for paragraph in paragraphs
            if paragraph.embedding is not None
        ]
        session.run(_ADD_PASSAGES_CYPHER, {**scope, "passages": passage_rows})
        session.run(_ADD_DETAILS_CYPHER, {**scope, "details": detail_rows})
        session.run(_REMOVE_REPLACED_EMBEDDINGS_CYPHER, {**scope, "paragraph_ids": [paragraph.id for paragraph in paragraphs]})
        session.run(_ADD_PARAGRAPH_EMBEDDINGS_CYPHER, {**scope, "embeddings": embedding_rows})
