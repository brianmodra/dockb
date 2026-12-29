"""Keeps the passage index true to the manuscript when a save changes or deletes text.

`services/README_passage_search.md` says what makes a passage stale. The repositories
that write chapters and paragraphs call these functions with the session of their own
write, so that the index changes in the same transaction as the text.
"""

from __future__ import annotations

import hashlib
from typing import Any

from dockb.infrastructure.neo4j.session_like import SessionLike


def passage_text_hash(text: str) -> str:
    """The hash that tells whether an indexed paragraph still has the text it was indexed with."""
    return hashlib.sha256("".join(text.split()).encode()).hexdigest()


BLANK_TEXT_HASH = passage_text_hash("")

# A blank paragraph has no embedding, so a missing one stands for the hash of blank text.
_OUTDATE_CHANGED_PARAGRAPHS_CYPHER = """
UNWIND $rows AS row
MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
OPTIONAL MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p)
WITH DISTINCT p, e, row
WHERE coalesce(e.text_hash, $blank_text_hash) <> row.text_hash
OPTIONAL MATCH (x:Passage)-[:COVERS]->(p)
SET x.stale = true
WITH DISTINCT e
DETACH DELETE e
"""

_FORGET_DELETED_PARAGRAPHS_CYPHER = """
UNWIND $rows AS row
MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
OPTIONAL MATCH (x:Passage)-[:COVERS]->(p)
SET x.stale = true
WITH DISTINCT p
MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p)
DETACH DELETE e
"""

_OUTDATE_REARRANGED_PASSAGES_CYPHER = """
MATCH (x:Passage)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
MATCH (x)-[:COVERS]->(p:Paragraph)
WITH x, collect(p.id) AS covered
WITH x, covered, [i IN range(0, size($paragraph_ids) - 1) WHERE $paragraph_ids[i] IN covered] AS positions
WHERE size(positions) < size(covered) OR positions[-1] - positions[0] >= size(covered)
SET x.stale = true
"""

# A paragraph that has already moved to another chapter keeps its embedding.
_DELETE_EMBEDDINGS_OF_LOST_PARAGRAPHS_CYPHER = """
MATCH (p:Paragraph)-[:PART_OF]->(c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
WHERE NOT p.id IN $paragraph_ids AND NOT EXISTS { MATCH (p)-[:PART_OF]->(other:Chapter) WHERE other.id <> $chapter_id }
MATCH (e:ParagraphEmbedding)-[:PART_OF]->(p)
DETACH DELETE e
"""

_DELETE_CHAPTER_PASSAGES_CYPHER = """
MATCH (x:Passage)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (detail:PassageDetail)-[:PART_OF]->(x)
DETACH DELETE detail, x
"""

_DELETE_CHAPTER_EMBEDDINGS_CYPHER = """
MATCH (e:ParagraphEmbedding)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
DETACH DELETE e
"""

_DELETE_DOCUMENT_PASSAGES_CYPHER = """
MATCH (x:Passage)-[:PART_OF]->(c:Chapter)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE NOT c.id IN $keep_chapter_ids
OPTIONAL MATCH (detail:PassageDetail)-[:PART_OF]->(x)
DETACH DELETE detail, x
"""

_DELETE_DOCUMENT_EMBEDDINGS_CYPHER = """
MATCH (e:ParagraphEmbedding)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(c:Chapter)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE NOT c.id IN $keep_chapter_ids
DETACH DELETE e
"""


def outdate_changed_paragraphs(session: SessionLike, rows: list[dict[str, Any]]) -> None:
    """Drop the embedding, and outdate the passage, of each paragraph whose text is not the indexed one."""
    if rows:
        session.run(_OUTDATE_CHANGED_PARAGRAPHS_CYPHER, {"rows": rows, "owner": rows[0]["owner"], "blank_text_hash": BLANK_TEXT_HASH})


def forget_deleted_paragraphs(session: SessionLike, rows: list[dict[str, Any]]) -> None:
    """Outdate the passages of paragraphs about to be deleted, and delete their embeddings."""
    if rows:
        session.run(_FORGET_DELETED_PARAGRAPHS_CYPHER, {"rows": rows, "owner": rows[0]["owner"]})


def outdate_rearranged_passages(session: SessionLike, *, chapter_id: str, paragraph_ids: list[str], owner: str) -> None:
    """Outdate the passages that *paragraph_ids*, the chapter's new order, breaks apart, and forget the paragraphs it loses."""
    params = {"chapter_id": chapter_id, "paragraph_ids": paragraph_ids, "owner": owner}
    session.run(_OUTDATE_REARRANGED_PASSAGES_CYPHER, params)
    session.run(_DELETE_EMBEDDINGS_OF_LOST_PARAGRAPHS_CYPHER, params)


def delete_chapter_index(session: SessionLike, *, chapter_id: str, owner: str) -> None:
    """Delete everything the index holds of a chapter about to be deleted."""
    params = {"chapter_id": chapter_id, "owner": owner}
    session.run(_DELETE_CHAPTER_PASSAGES_CYPHER, params)
    session.run(_DELETE_CHAPTER_EMBEDDINGS_CYPHER, params)


def delete_document_index(session: SessionLike, *, document_id: str, owner: str, keep_chapter_ids: list[str]) -> None:
    """Delete everything the index holds of the document's chapters, except *keep_chapter_ids*."""
    params = {"document_id": document_id, "owner": owner, "keep_chapter_ids": keep_chapter_ids}
    session.run(_DELETE_DOCUMENT_PASSAGES_CYPHER, params)
    session.run(_DELETE_DOCUMENT_EMBEDDINGS_CYPHER, params)
