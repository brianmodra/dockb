"""Repository for persisting Paragraph models to Neo4j."""

import logging
from typing import Any

from dockb.infrastructure.neo4j.base import BaseRepository
from dockb.infrastructure.neo4j.session_like import SessionLike
from dockb.models.base import DataState
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence, sentence_from_record
from dockb.models.token import POS, Token, Type
from dockb.repositories.ownership import owned_node_exists
from dockb.repositories.passage_invalidation import forget_deleted_paragraphs, outdate_changed_paragraphs, passage_text_hash
from dockb.repositories.token_formatting import token_formatting

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Write Cypher
# ---------------------------------------------------------------------------

_NEW_CYPHER = """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
MERGE (p:Paragraph {id: $paragraph_id})
MERGE (p)-[:PART_OF]->(c)
SET p.layout_kind = $layout_kind, p.layout_variant = $layout_variant, p.manual_speakers = $manual_speakers
WITH p
UNWIND $sentences AS s
MERGE (sent:Sentence {id: s.id})
MERGE (sent)-[r:PART_OF]->(p)
SET r.index = s.index
"""


# A changed paragraph's mention verdicts describe its old text: they become
# stale (state 4) so the mention passes re-judge them, and a "mentions nobody"
# stamp is cleared (state 1). Unchanged verdicts would be skipped by every pass.
_INVALIDATE_MENTIONS_CYPHER = """
WITH DISTINCT p
OPTIONAL MATCH (p)-[m:MENTIONS]->()
WITH p, collect(m) AS rels
FOREACH (m IN rels | SET m.stale = true)
WITH p, rels
WHERE size(rels) = 0
SET p.mentions_checked_at = null
"""

# A sentence that has moved to another paragraph only loses its link to this one.
_PRUNE_SENTENCES_CYPHER = """
WITH p, COLLECT(s.id) AS keep_ids
OPTIONAL MATCH (p)<-[r:PART_OF]-(orphan:Sentence)
WHERE NOT orphan.id IN keep_ids
DELETE r
WITH p, CASE WHEN EXISTS { (orphan)-[:PART_OF]->(:Paragraph) } THEN null ELSE orphan END AS orphan
OPTIONAL MATCH (t:Token)-[:PART_OF]->(orphan)
DETACH DELETE orphan, t
"""

_CHANGED_CYPHER = _NEW_CYPHER + _PRUNE_SENTENCES_CYPHER + _INVALIDATE_MENTIONS_CYPHER

_DELETE_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE u, t, s, p
"""

# ---------------------------------------------------------------------------
# Batched write Cypher — the same writes over `UNWIND $rows AS row`.
# ---------------------------------------------------------------------------

_NEW_ROWS_CYPHER = """
UNWIND $rows AS row
MATCH (c:Chapter {id: row.chapter_id})-[:PART_OF]->(:Document {owner: row.owner})
MERGE (p:Paragraph {id: row.paragraph_id})
MERGE (p)-[:PART_OF]->(c)
SET p.layout_kind = row.layout_kind, p.layout_variant = row.layout_variant, p.manual_speakers = row.manual_speakers
WITH p, row
UNWIND row.sentences AS s
MERGE (sent:Sentence {id: s.id})
MERGE (sent)-[r:PART_OF]->(p)
SET r.index = s.index
"""

_CHANGED_ROWS_CYPHER = _NEW_ROWS_CYPHER + _PRUNE_SENTENCES_CYPHER + _INVALIDATE_MENTIONS_CYPHER

_DELETE_ROWS_CYPHER = """
UNWIND $rows AS row
MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE u, t, s, p
"""

# ---------------------------------------------------------------------------
# Read Cypher
# ---------------------------------------------------------------------------

_LIST_BY_CHAPTER_CYPHER = """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
MATCH (p:Paragraph)-[:PART_OF]->(c)
RETURN p.id AS id
ORDER BY p.id
"""

_LOAD_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (s:Sentence)-[rs:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[rt:PART_OF]->(s)
RETURN
  p.id AS paragraph_id,
  p.layout_kind AS paragraph_layout_kind, p.layout_variant AS paragraph_layout_variant,
  p.manual_speakers AS paragraph_manual_speakers,
  s.id AS sentence_id, rs.index AS sentence_index,
  s.is_dialogue AS sentence_is_dialogue,
  s.dialogue_start_token AS sentence_dialogue_start_token,
  s.dialogue_end_token AS sentence_dialogue_end_token,
  s.dialogue_checked_at AS sentence_dialogue_checked_at,
  s.dialogue_spans AS sentence_dialogue_spans,
  t.id AS token_id, rt.index AS token_index,
  t.text AS token_text, t.type AS token_type,
  t.trailing_ws AS token_trailing_ws, t.pos AS token_pos,
  t.lemma AS token_lemma, t.is_digit AS token_is_digit,
  t.like_num AS token_like_num, t.is_alpha AS token_is_alpha,
  t.is_stop AS token_is_stop,
  t.style AS token_style, t.weight AS token_weight,
  t.family AS token_family, t.size AS token_size,
  t.decoration AS token_decoration
ORDER BY sentence_index, token_index
"""


class ParagraphRepository(BaseRepository[Paragraph]):
    """Persists Paragraph models to Neo4j."""

    @property
    def _new_cypher(self) -> str:
        return _NEW_CYPHER

    @property
    def _changed_cypher(self) -> str:
        return _CHANGED_CYPHER

    @property
    def _delete_cypher(self) -> str:
        return _DELETE_CYPHER

    def save(self, model: Paragraph, *, session: SessionLike | None = None, **parent_ids: str) -> None:
        """Persist *model*, correcting the passage index first."""
        if not model.dirty:
            self._correct_passage_index([(model, parent_ids)], session or self._session)
        super().save(model, session=session, **parent_ids)

    @staticmethod
    def _correct_passage_index(entries: list[tuple[Paragraph, dict[str, str]]], session: SessionLike) -> None:
        """Runs before the write, while the paragraphs it deletes can still be found."""
        changed, deleted = (
            [
                {"paragraph_id": model.id, "owner": parent_ids["owner"], "text_hash": passage_text_hash(model.get_text())}
                for model, parent_ids in entries
                if model.state is state
            ]
            for state in (DataState.CHANGED, DataState.DELETED)
        )
        outdate_changed_paragraphs(session, changed)
        forget_deleted_paragraphs(session, deleted)

    def _build_params(self, model: Paragraph, **parent_ids: str) -> dict[str, Any]:
        return {
            "chapter_id": parent_ids["chapter_id"],
            "owner": parent_ids["owner"],
            "paragraph_id": model.id,
            "layout_kind": model.layout_kind,
            "layout_variant": model.layout_variant,
            "manual_speakers": list(model.manual_speakers),
            "sentences": [{"id": s.id, "index": i} for i, s in enumerate(model.sentences)],
        }

    def save_many(
        self,
        entries: list[tuple[Paragraph, dict[str, str]]],
        *,
        session: SessionLike | None = None,
    ) -> None:
        """Persist many paragraphs — one UNWIND query per data state."""
        for model, _ in entries:
            if model.dirty:
                raise ValueError(f"{type(model).__name__} is dirty, cannot save")
        self._correct_passage_index(entries, session or self._session)
        for state, cypher in (
            (DataState.NEW, _NEW_ROWS_CYPHER),
            (DataState.CHANGED, _CHANGED_ROWS_CYPHER),
            (DataState.DELETED, _DELETE_ROWS_CYPHER),
        ):
            rows = [self._build_params(model, **parent_ids) for model, parent_ids in entries if model.state is state]
            self._run_batched(cypher, rows, session=session)

    def owns_chapter(self, chapter_id: str, owner: str) -> bool:
        """Return whether *chapter_id* — the parent this repository writes through — is *owner*'s.

        Asked before a create, because the write's ``MATCH`` on the chapter that matches
        nothing writes nothing and reports no error: without this the route would answer
        200 for a paragraph that does not exist.
        """
        return owned_node_exists(self._session, "Chapter", chapter_id, owner)

    def list_by_chapter(self, chapter_id: str, owner: str) -> list[dict[str, str]]:
        """Return ``[{id}]`` summaries for paragraphs belonging to *chapter_id*.

        A chapter *owner* does not own yields the same empty list as one with no
        paragraphs, so its existence is not confirmable from here.
        """
        records = list(self._session.run(_LIST_BY_CHAPTER_CYPHER, {"chapter_id": chapter_id, "owner": owner}))
        return [{"id": r["id"]} for r in records]

    def load(self, paragraph_id: str, owner: str) -> Paragraph | None:  # pylint: disable=too-many-locals
        """Load a Paragraph and its full child hierarchy from Neo4j.

        Returns None when no paragraph with *paragraph_id* hangs under a document *owner*
        owns — the same answer as when no such paragraph exists at all, so a paragraph id
        belonging to another account is not confirmable.
        """
        logger.debug("Load Paragraph %s", paragraph_id)
        records = list(self._session.run(_LOAD_CYPHER, {"paragraph_id": paragraph_id, "owner": owner}))
        if not records:
            return None

        first = records[0]
        if first.get("paragraph_id") is None:
            return None

        paragraph = Paragraph(
            id=first["paragraph_id"],
            state=DataState.SYNC,
            layout_kind=first.get("paragraph_layout_kind") or "normal",
            layout_variant=first.get("paragraph_layout_variant") or "",
            manual_speakers=list(first.get("paragraph_manual_speakers") or []),
        )

        seen_sentences: set[str] = set()
        current_sentence: Sentence | None = None

        for rec in records:
            s_id = rec.get("sentence_id")
            if s_id is not None and s_id not in seen_sentences:
                seen_sentences.add(s_id)
                current_sentence = sentence_from_record(rec)
                paragraph.sentences.append(current_sentence)

            t_id = rec.get("token_id")
            if t_id is not None and current_sentence is not None:
                _type = Type(rec["token_type"]) if rec.get("token_type") else Type._
                _pos = POS(rec["token_pos"]) if rec.get("token_pos") else POS._
                token = Token(
                    id=t_id,
                    text=rec.get("token_text", ""),
                    type=_type,
                    trailing_ws=rec.get("token_trailing_ws", ""),
                    pos=_pos,
                    lemma=rec.get("token_lemma", ""),
                    is_digit=bool(rec.get("token_is_digit", False)),
                    like_num=bool(rec.get("token_like_num", False)),
                    is_alpha=bool(rec.get("token_is_alpha", False)),
                    is_stop=bool(rec.get("token_is_stop", False)),
                    **token_formatting(rec),
                    state=DataState.SYNC,
                )
                current_sentence.tokens.append(token)

        logger.debug("Loaded Paragraph: %d sentences", len(paragraph.sentences))
        return paragraph
