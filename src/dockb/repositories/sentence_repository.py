"""Repository for persisting Sentence models to Neo4j."""

import logging
from collections.abc import Sequence
from typing import Any

from dockb.infrastructure.neo4j.base import BaseRepository
from dockb.infrastructure.neo4j.session_like import SessionLike
from dockb.models.base import DataState
from dockb.models.sentence import Sentence, flatten_dialogue_spans, sentence_from_record
from dockb.models.token import POS, Token, Type
from dockb.models.utterance import UNRESOLVED_CHARACTER_ID, PlacedUtterance, SpeakerEdge, UtteranceRecord
from dockb.repositories.ownership import owned_node_exists
from dockb.repositories.token_formatting import token_formatting

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Write Cypher
# ---------------------------------------------------------------------------

_NEW_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
MERGE (s:Sentence {id: $sentence_id})
MERGE (s)-[:PART_OF]->(p)
WITH s
UNWIND $tokens AS t
MERGE (tok:Token {id: t.id})
ON CREATE SET
  tok.text = t.text,
  tok.type = t.type,
  tok.trailing_ws = t.trailing_ws,
  tok.pos = t.pos,
  tok.lemma = t.lemma,
  tok.dep = t.dep,
  tok.is_digit = t.is_digit,
  tok.like_num = t.like_num,
  tok.is_alpha = t.is_alpha,
  tok.is_stop = t.is_stop,
  tok.style = t.style,
  tok.weight = t.weight,
  tok.family = t.family,
  tok.size = t.size,
  tok.decoration = t.decoration
ON MATCH SET
  tok.text = t.text,
  tok.type = t.type,
  tok.trailing_ws = t.trailing_ws,
  tok.pos = t.pos,
  tok.lemma = t.lemma,
  tok.dep = t.dep,
  tok.is_digit = t.is_digit,
  tok.like_num = t.like_num,
  tok.is_alpha = t.is_alpha,
  tok.is_stop = t.is_stop,
  tok.style = t.style,
  tok.weight = t.weight,
  tok.family = t.family,
  tok.size = t.size,
  tok.decoration = t.decoration
MERGE (tok)-[r:PART_OF]->(s)
SET r.index = t.index
"""

_INVALIDATE_DIALOGUE_CYPHER = """
WITH s
SET s.dialogue_checked_at = null
"""

_RESET_CHAPTER_DIALOGUE_CYPHER = """
MATCH (s:Sentence)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
SET s.dialogue_checked_at = null
WITH s
OPTIONAL MATCH (s)-[spoken:SPOKEN_BY]->(:Chapter)
DELETE spoken
"""

_OUTDATE_DOCUMENT_DIALOGUE_CYPHER = """
MATCH (s:Sentence)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
SET s.dialogue_checked_at = null
"""

_DELETE_CHAPTER_UTTERANCES_CYPHER = """
MATCH (u:Utterance)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
DETACH DELETE u
"""

_DELETE_UNKEPT_UTTERANCES_CYPHER = """
MATCH (u:Utterance)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
WHERE NOT u.id IN $keep_ids
DETACH DELETE u
"""

# The deterministic speaker is replaced on every pass, because the narration
# around an unchanged quote can change. The manual correction is replaced too,
# because the pass works out afresh from the paragraph's entries which quote
# each one applies to. The model's edges are left for its own pass. Spans are
# written last, so an utterance whose quote covers no token still gets its speaker.
_WRITE_UTTERANCES_CYPHER = """
UNWIND $rows AS row
MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
MERGE (u:Utterance {id: row.id})
SET u.paragraph_id = row.paragraph_id,
    u.ordinal = row.ordinal,
    u.text = row.text,
    u.text_hash = row.text_hash,
    u.checked_at = row.checked_at
MERGE (u)-[:PART_OF]->(p)
WITH u, row
OPTIONAL MATCH (u)-[old_span:SPANS]->(:Sentence)
WITH u, row, collect(old_span) AS old_spans
FOREACH (old IN old_spans | DELETE old)
WITH u, row
OPTIONAL MATCH (u)-[det:SPOKEN_BY]->(:Chapter)
WHERE det.method IN ['name', 'gender', 'unresolved', 'manual']
WITH u, row, collect(det) AS replaced
FOREACH (old IN replaced | DELETE old)
WITH u, row
MERGE (c:Chapter {id: row.speaker.character_id})
ON CREATE SET c.category = 'Character', c.title = 'unresolved'
MERGE (u)-[spoken:SPOKEN_BY {method: row.speaker.method}]->(c)
SET spoken.confidence = row.speaker.confidence,
    spoken.reference = row.speaker.reference
FOREACH (correction IN CASE WHEN row.manual IS NULL THEN [] ELSE [row.manual] END |
  MERGE (corrected:Chapter {id: correction.character_id})
  ON CREATE SET corrected.category = 'Character', corrected.title = 'unresolved'
  MERGE (u)-[manual:SPOKEN_BY {method: 'manual'}]->(corrected)
  SET manual.confidence = 1.0,
      manual.text_changed = correction.text_changed,
      manual.speaker_unknown = correction.speaker_unknown
)
WITH u, row
UNWIND row.spans AS span
MATCH (s:Sentence {id: span.sentence_id})
MERGE (u)-[r:SPANS]->(s)
SET r.start_token = span.start_token,
    r.end_token = span.end_token
"""

_INVALIDATE_NAMES_CYPHER = """
WITH DISTINCT s
OPTIONAL MATCH (s)<-[:PART_OF]-(:Token)-[names:NAMES|REFERS_TO]->()
DELETE names
"""

_CHANGED_CYPHER = _NEW_CYPHER + """
WITH s, COLLECT(t.id) AS keep_ids
OPTIONAL MATCH (s)<-[r:PART_OF]-(orphan:Token)
WHERE NOT orphan.id IN keep_ids
DETACH DELETE orphan
""" + _INVALIDATE_DIALOGUE_CYPHER + _INVALIDATE_NAMES_CYPHER

_DELETE_CYPHER = """
MATCH (s:Sentence {id: $sentence_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE t, s
"""

# ---------------------------------------------------------------------------
# Batched write Cypher — the same writes over `UNWIND $rows AS row`.
# ---------------------------------------------------------------------------

_NEW_ROWS_CYPHER = """
UNWIND $rows AS row
MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
MERGE (s:Sentence {id: row.sentence_id})
MERGE (s)-[:PART_OF]->(p)
WITH s, row
UNWIND row.tokens AS t
MERGE (tok:Token {id: t.id})
ON CREATE SET
  tok.text = t.text,
  tok.type = t.type,
  tok.trailing_ws = t.trailing_ws,
  tok.pos = t.pos,
  tok.lemma = t.lemma,
  tok.dep = t.dep,
  tok.is_digit = t.is_digit,
  tok.like_num = t.like_num,
  tok.is_alpha = t.is_alpha,
  tok.is_stop = t.is_stop,
  tok.style = t.style,
  tok.weight = t.weight,
  tok.family = t.family,
  tok.size = t.size,
  tok.decoration = t.decoration
ON MATCH SET
  tok.text = t.text,
  tok.type = t.type,
  tok.trailing_ws = t.trailing_ws,
  tok.pos = t.pos,
  tok.lemma = t.lemma,
  tok.dep = t.dep,
  tok.is_digit = t.is_digit,
  tok.like_num = t.like_num,
  tok.is_alpha = t.is_alpha,
  tok.is_stop = t.is_stop,
  tok.style = t.style,
  tok.weight = t.weight,
  tok.family = t.family,
  tok.size = t.size,
  tok.decoration = t.decoration
MERGE (tok)-[r:PART_OF]->(s)
SET r.index = t.index
"""

_CHANGED_ROWS_CYPHER = _NEW_ROWS_CYPHER + """
WITH s, COLLECT(t.id) AS keep_ids
OPTIONAL MATCH (s)<-[r:PART_OF]-(orphan:Token)
WHERE NOT orphan.id IN keep_ids
DETACH DELETE orphan
""" + _INVALIDATE_DIALOGUE_CYPHER + _INVALIDATE_NAMES_CYPHER

_DELETE_ROWS_CYPHER = """
UNWIND $rows AS row
MATCH (s:Sentence {id: row.sentence_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE t, s
"""

# ---------------------------------------------------------------------------
# Read Cypher
# ---------------------------------------------------------------------------

_LIST_BY_PARAGRAPH_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
MATCH (s:Sentence)-[:PART_OF]->(p)
RETURN s.id AS id
ORDER BY s.id
"""

_LOAD_CYPHER = """
MATCH (s:Sentence {id: $sentence_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (t:Token)-[rt:PART_OF]->(s)
RETURN
  s.id AS sentence_id,
  s.is_dialogue AS sentence_is_dialogue,
  s.dialogue_start_token AS sentence_dialogue_start_token,
  s.dialogue_end_token AS sentence_dialogue_end_token,
  s.dialogue_checked_at AS sentence_dialogue_checked_at,
  s.dialogue_spans AS sentence_dialogue_spans,
  t.id AS token_id, rt.index AS token_index,
  t.text AS token_text, t.type AS token_type,
  t.trailing_ws AS token_trailing_ws, t.pos AS token_pos,
  t.lemma AS token_lemma, t.dep AS token_dep, t.is_digit AS token_is_digit,
  t.like_num AS token_like_num, t.is_alpha AS token_is_alpha,
  t.is_stop AS token_is_stop,
  t.style AS token_style, t.weight AS token_weight,
  t.family AS token_family, t.size AS token_size,
  t.decoration AS token_decoration
ORDER BY token_index
"""

_STAMP_DIALOGUE_CYPHER = """
UNWIND $rows AS row
MATCH (s:Sentence {id: row.sentence_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
SET s.is_dialogue = row.is_dialogue,
    s.dialogue_start_token = row.start_token,
    s.dialogue_end_token = row.end_token,
    s.dialogue_checked_at = row.checked_at,
    s.dialogue_spans = row.spans
WITH s, row
UNWIND row.tokens AS token
MATCH (t:Token {id: token.id})-[rt:PART_OF]->(s)
SET t.text = token.text, t.trailing_ws = token.trailing_ws
"""

_EDGES_COLLECT = """collect({
         character_id: c.id, title: c.title, method: spoken.method, confidence: spoken.confidence,
         reference: spoken.reference, text_changed: spoken.text_changed,
         overrides_manual: spoken.overrides_manual, reason: spoken.reason,
         speaker_unknown: spoken.speaker_unknown
       }) AS edges"""

_LIST_UTTERANCES_CYPHER = f"""
MATCH (u:Utterance)-[:PART_OF]->(p:Paragraph)-[rp:PART_OF]->(:Chapter {{id: $chapter_id}})-[:PART_OF]->(:Document {{owner: $owner}})
OPTIONAL MATCH (u)-[spoken:SPOKEN_BY]->(c:Chapter)
WITH u, p, rp, {_EDGES_COLLECT}
RETURN u.id AS id, p.id AS paragraph_id, u.ordinal AS ordinal, u.text AS text, u.text_hash AS text_hash, edges
ORDER BY rp.index, u.ordinal
"""

_LIST_DOCUMENT_UTTERANCES_CYPHER = f"""
MATCH (u:Utterance)-[:PART_OF]->(p:Paragraph)-[rp:PART_OF]->(ch:Chapter)-[:PART_OF]->(:Document {{id: $document_id, owner: $owner}})
OPTIONAL MATCH (u)-[spoken:SPOKEN_BY]->(c:Chapter)
WITH ch, u, p, rp, {_EDGES_COLLECT}
RETURN ch.id AS chapter_id, u.id AS id, p.id AS paragraph_id, u.ordinal AS ordinal, u.text AS text, u.text_hash AS text_hash, edges
ORDER BY chapter_id, rp.index, u.ordinal
"""

_LIST_PLACED_UTTERANCES_CYPHER = f"""
MATCH (u:Utterance)-[:PART_OF]->(p:Paragraph)-[rp:PART_OF]->(ch:Chapter)-[rc:PART_OF]->(:Document {{id: $document_id, owner: $owner}})
WHERE ($chapter_id IS NULL OR ch.id = $chapter_id) AND ($pattern IS NULL OR u.text =~ $pattern)
OPTIONAL MATCH (u)-[spoken:SPOKEN_BY]->(c:Chapter)
WITH ch, rc, u, p, rp, {_EDGES_COLLECT}
RETURN ch.id AS chapter_id, ch.title AS chapter_title, rc.index AS chapter_index, rp.index AS paragraph_index,
       u.id AS id, p.id AS paragraph_id, u.ordinal AS ordinal, u.text AS text, u.text_hash AS text_hash, edges
ORDER BY chapter_index, paragraph_index, ordinal
"""

_MANUSCRIPT_PARAGRAPH_UTTERANCES_CYPHER = """
MATCH (p:Paragraph)-[:PART_OF]->(ch:Chapter)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE coalesce(ch.category, 'Chapter') <> 'Character'
OPTIONAL MATCH (u:Utterance)-[:SPANS]->(:Sentence)-[:PART_OF]->(p)
RETURN p.id AS id, collect(DISTINCT u.id) AS utterance_ids
"""

_UTTERANCE_TOKENS_CYPHER = """
MATCH (u:Utterance)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
MATCH (u)-[r:SPANS]->(s:Sentence)<-[pt:PART_OF]-(t:Token)
WHERE pt.index >= r.start_token AND pt.index <= r.end_token
RETURN u.id AS id, collect(t.id) AS token_ids
"""

_STAMP_MODEL_SPEAKERS_CYPHER = """
UNWIND $rows AS row
MATCH (u:Utterance {id: row.utterance_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
OPTIONAL MATCH (u)-[old:SPOKEN_BY {method: 'model'}]->(:Chapter)
WITH u, row, collect(old) AS previous
FOREACH (edge IN previous | DELETE edge)
WITH u, row
MATCH (c:Chapter {id: row.character_id})
MERGE (u)-[spoken:SPOKEN_BY {method: 'model'}]->(c)
SET spoken.confidence = row.confidence,
    spoken.overrides_manual = row.overrides_manual,
    spoken.reason = row.reason
"""

_CLEAR_MODEL_SPEAKERS_CYPHER = """
UNWIND $rows AS row
MATCH (u:Utterance {id: row.utterance_id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: row.owner})
MATCH (u)-[old:SPOKEN_BY {method: 'model'}]->(:Chapter)
DELETE old
"""

_LOAD_UTTERANCE_CYPHER = f"""
MATCH (u:Utterance {{id: $utterance_id}})-[:PART_OF]->(p:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {{owner: $owner}})
OPTIONAL MATCH (u)-[spoken:SPOKEN_BY]->(c:Chapter)
WITH u, p, {_EDGES_COLLECT}
RETURN u.id AS id, p.id AS paragraph_id, u.ordinal AS ordinal, u.text AS text, u.text_hash AS text_hash, edges
"""

_LIST_PARAGRAPH_UTTERANCES_CYPHER = f"""
MATCH (u:Utterance)-[:PART_OF]->(p:Paragraph {{id: $paragraph_id}})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {{owner: $owner}})
OPTIONAL MATCH (u)-[spoken:SPOKEN_BY]->(c:Chapter)
WITH u, p, {_EDGES_COLLECT}
RETURN u.id AS id, p.id AS paragraph_id, u.ordinal AS ordinal, u.text AS text, u.text_hash AS text_hash, edges
ORDER BY u.ordinal
"""


def _utterance_record(record: Any) -> UtteranceRecord:
    """A stored utterance read back, its edges sorted by method and then character id so equal graphs read back equally."""
    edges = sorted(
        (_speaker_edge(edge) for edge in record["edges"] if edge["method"] is not None),
        key=lambda edge: (edge.method, edge.character_id),
    )
    return UtteranceRecord(
        id=record["id"],
        paragraph_id=record["paragraph_id"],
        ordinal=record["ordinal"],
        text=record["text"],
        text_hash=record["text_hash"],
        edges=tuple(edges),
    )


def _speaker_edge(edge: dict[str, Any]) -> SpeakerEdge:
    """One verdict read back; the unresolved sentinel has no title because it is not a character."""
    return SpeakerEdge(
        character_id=edge["character_id"],
        title=None if edge["character_id"] == UNRESOLVED_CHARACTER_ID else edge["title"],
        method=edge["method"],
        confidence=edge["confidence"],
        reference=edge["reference"] or "",
        text_changed=bool(edge["text_changed"]),
        overrides_manual=bool(edge["overrides_manual"]),
        reason=edge["reason"] or "",
        speaker_unknown=bool(edge["speaker_unknown"]),
    )


class SentenceRepository(BaseRepository[Sentence]):
    """Persists Sentence models to Neo4j."""

    @property
    def _new_cypher(self) -> str:
        return _NEW_CYPHER

    @property
    def _changed_cypher(self) -> str:
        return _CHANGED_CYPHER

    @property
    def _delete_cypher(self) -> str:
        return _DELETE_CYPHER

    def _build_params(self, model: Sentence, **parent_ids: str) -> dict[str, Any]:
        return {
            "paragraph_id": parent_ids["paragraph_id"],
            "owner": parent_ids["owner"],
            "sentence_id": model.id,
            "tokens": [self._token_to_dict(token, index) for index, token in enumerate(model.tokens)],
        }

    def _token_to_dict(self, token: Token, index: int) -> dict[str, Any]:
        """Serialize a Token to a dict for Cypher parameters."""
        return {
            "id": token.id,
            "text": token.text,
            "type": token.type.value,
            "trailing_ws": token.trailing_ws,
            "pos": token.pos.value,
            "lemma": token.lemma,
            "dep": token.dep,
            "is_digit": token.is_digit,
            "like_num": token.like_num,
            "is_alpha": token.is_alpha,
            "is_stop": token.is_stop,
            "style": token.style.value,
            "weight": token.weight.value,
            "family": token.family.value,
            "size": token.size,
            "decoration": token.decoration.value,
            "index": index,
        }

    def save_many(
        self,
        entries: list[tuple[Sentence, dict[str, str]]],
        *,
        session: SessionLike | None = None,
    ) -> None:
        """Persist many sentences — one UNWIND query per data state."""
        for model, _ in entries:
            if model.dirty:
                raise ValueError(f"{type(model).__name__} is dirty, cannot save")
        for state, cypher in (
            (DataState.NEW, _NEW_ROWS_CYPHER),
            (DataState.CHANGED, _CHANGED_ROWS_CYPHER),
            (DataState.DELETED, _DELETE_ROWS_CYPHER),
        ):
            rows = [self._build_params(model, **parent_ids) for model, parent_ids in entries if model.state is state]
            self._run_batched(cypher, rows, session=session)

    def owns_paragraph(self, paragraph_id: str, owner: str) -> bool:
        """Return whether *paragraph_id* — the parent this repository writes through — is *owner*'s.

        Asked before a create, because the write's ``MATCH`` on the paragraph that matches
        nothing writes nothing and reports no error: without this the route would answer
        200 for a sentence that does not exist.
        """
        return owned_node_exists(self._session, "Paragraph", paragraph_id, owner)

    def list_by_paragraph(self, paragraph_id: str, owner: str) -> list[dict[str, str]]:
        """Return ``[{id}]`` summaries for sentences belonging to *paragraph_id*.

        A paragraph *owner* does not own yields the same empty list as one with no
        sentences, so its existence is not confirmable from here.
        """
        records = list(self._session.run(_LIST_BY_PARAGRAPH_CYPHER, {"paragraph_id": paragraph_id, "owner": owner}))
        return [{"id": r["id"]} for r in records]

    def load(self, sentence_id: str, owner: str) -> Sentence | None:
        """Load a Sentence and its Tokens from Neo4j.

        Returns None when no sentence with *sentence_id* hangs under a document *owner*
        owns — the same answer as when no such sentence exists at all, so a sentence id
        belonging to another account is not confirmable.
        """
        logger.debug("Load Sentence %s", sentence_id)
        records = list(self._session.run(_LOAD_CYPHER, {"sentence_id": sentence_id, "owner": owner}))
        if not records:
            return None

        first = records[0]
        if first.get("sentence_id") is None:
            return None

        sentence = sentence_from_record(first)

        for rec in records:
            t_id = rec.get("token_id")
            if t_id is not None:
                _type = Type(rec["token_type"]) if rec.get("token_type") else Type._
                _pos = POS(rec["token_pos"]) if rec.get("token_pos") else POS._
                token = Token(
                    id=t_id,
                    text=rec.get("token_text", ""),
                    type=_type,
                    trailing_ws=rec.get("token_trailing_ws", ""),
                    pos=_pos,
                    lemma=rec.get("token_lemma", ""),
                    dep=rec.get("token_dep", ""),
                    is_digit=bool(rec.get("token_is_digit", False)),
                    like_num=bool(rec.get("token_like_num", False)),
                    is_alpha=bool(rec.get("token_is_alpha", False)),
                    is_stop=bool(rec.get("token_is_stop", False)),
                    **token_formatting(rec),
                    state=DataState.SYNC,
                )
                sentence.tokens.append(token)

        logger.debug("Loaded Sentence: %d tokens", len(sentence.tokens))
        return sentence

    def stamp_dialogue(
        self,
        stamps: Sequence[dict[str, Any]],
        *,
        owner: str,
        session: SessionLike | None = None,
    ) -> None:
        """Stamp dialogue verdicts, token ranges, and quote fixes onto sentences."""
        rows = [{**stamp, "owner": owner, "spans": flatten_dialogue_spans(stamp.get("spans", []))} for stamp in stamps]
        self._run_batched(_STAMP_DIALOGUE_CYPHER, rows, session=session)

    def reset_dialogue(self, chapter_id: str, *, owner: str) -> None:
        """Clear the chapter's dialogue so its next dialogue pass rebuilds it from the text.

        The stamps are cleared, the chapter's utterances are deleted, and any
        sentence-level SPOKEN_BY edges written before utterances existed go with them.
        """
        params = {"chapter_id": chapter_id, "owner": owner}
        self._session.run(_RESET_CHAPTER_DIALOGUE_CYPHER, params)
        self._session.run(_DELETE_CHAPTER_UTTERANCES_CYPHER, params)

    def outdate_document_dialogue(self, document_id: str, *, owner: str) -> None:
        """Make the next dialogue pass of each of the document's chapters check every sentence.

        The utterances stay until that pass, which keeps the model's speaker of
        every quote it finds again.
        """
        self._session.run(_OUTDATE_DOCUMENT_DIALOGUE_CYPHER, {"document_id": document_id, "owner": owner})

    def write_utterances(
        self,
        chapter_id: str,
        rows: Sequence[dict[str, Any]],
        *,
        owner: str,
        session: SessionLike | None = None,
    ) -> None:
        """Make *rows* the chapter's whole set of utterances.

        Each row carries an utterance's properties, its ``spans`` and its
        deterministic ``speaker``. Utterances of the chapter whose ids no row
        carries are deleted; an existing utterance keeps its non-deterministic
        ``SPOKEN_BY`` edges and has its spans, its deterministic edge and its
        ``manual`` edge replaced; a row's ``manual`` is None when no correction
        applies to it.
        """
        session = session or self._session
        keep_ids = [row["id"] for row in rows]
        session.run(_DELETE_UNKEPT_UTTERANCES_CYPHER, {"chapter_id": chapter_id, "owner": owner, "keep_ids": keep_ids})
        self._run_batched(_WRITE_UTTERANCES_CYPHER, [{**row, "owner": owner} for row in rows], session=session)

    def load_utterance(self, utterance_id: str, *, owner: str) -> UtteranceRecord | None:
        """The owner's utterance with *utterance_id*, or None when there is none."""
        records = list(self._session.run(_LOAD_UTTERANCE_CYPHER, {"utterance_id": utterance_id, "owner": owner}))
        if not records:
            return None
        return _utterance_record(records[0])

    def list_paragraph_utterances(self, paragraph_id: str, *, owner: str) -> list[UtteranceRecord]:
        """The utterances that start in the owner's paragraph, with their verdicts, in reading order."""
        records = self._session.run(_LIST_PARAGRAPH_UTTERANCES_CYPHER, {"paragraph_id": paragraph_id, "owner": owner})
        return [_utterance_record(record) for record in records]

    def utterance_tokens(self, chapter_id: str, *, owner: str) -> dict[str, list[str]]:
        """Each utterance of the owner's chapter mapped to the ids of the tokens its spans cover."""
        records = self._session.run(_UTTERANCE_TOKENS_CYPHER, {"chapter_id": chapter_id, "owner": owner})
        return {record["id"]: list(record["token_ids"]) for record in records}

    def list_utterances(self, chapter_id: str, *, owner: str) -> list[UtteranceRecord]:
        """Every utterance of the owner's chapter with its verdicts, in paragraph order and then ordinal."""
        records = self._session.run(_LIST_UTTERANCES_CYPHER, {"chapter_id": chapter_id, "owner": owner})
        return [_utterance_record(record) for record in records]

    def list_document_utterances(self, document_id: str, *, owner: str) -> dict[str, list[UtteranceRecord]]:
        """Every utterance of the owner's document with its verdicts, grouped by chapter id."""
        records = self._session.run(_LIST_DOCUMENT_UTTERANCES_CYPHER, {"document_id": document_id, "owner": owner})
        grouped: dict[str, list[UtteranceRecord]] = {}
        for record in records:
            grouped.setdefault(record["chapter_id"], []).append(_utterance_record(record))
        return grouped

    def list_placed_utterances(
        self, document_id: str, *, owner: str, chapter_id: str | None = None, pattern: str | None = None
    ) -> list[PlacedUtterance]:
        """The utterances of the owner's document with their verdicts and places, in reading order.

        *chapter_id* narrows them to one chapter, and *pattern* to those whose
        text matches it, as ``word_match.word_pattern`` writes it.
        """
        params = {"document_id": document_id, "owner": owner, "chapter_id": chapter_id, "pattern": pattern}
        return [
            PlacedUtterance(
                chapter_id=str(record["chapter_id"]),
                chapter_title=str(record["chapter_title"] or ""),
                chapter_index=int(record["chapter_index"] or 0),
                paragraph_index=int(record["paragraph_index"] or 0),
                record=_utterance_record(record),
            )
            for record in self._session.run(_LIST_PLACED_UTTERANCES_CYPHER, params)
        ]

    def manuscript_paragraph_utterances(self, document_id: str, *, owner: str) -> dict[str, list[str]]:
        """Every paragraph id of the manuscript chapters mapped to the ids of the utterances that run through it."""
        records = self._session.run(_MANUSCRIPT_PARAGRAPH_UTTERANCES_CYPHER, {"document_id": document_id, "owner": owner})
        return {record["id"]: record["utterance_ids"] for record in records}

    def stamp_model_speakers(
        self,
        rows: Sequence[dict[str, Any]],
        *,
        owner: str,
        session: SessionLike | None = None,
    ) -> None:
        """Replace each named utterance's ``model`` edge with the row's verdict.

        A row carries ``utterance_id``, ``character_id``, ``confidence``,
        ``overrides_manual`` and ``reason``.
        """
        self._run_batched(_STAMP_MODEL_SPEAKERS_CYPHER, [{**row, "owner": owner} for row in rows], session=session)

    def clear_model_speakers(self, utterance_ids: Sequence[str], *, owner: str) -> None:
        """Delete the ``model`` edge of each named utterance, keeping its other verdicts."""
        self._run_batched(_CLEAR_MODEL_SPEAKERS_CYPHER, [{"utterance_id": utterance_id, "owner": owner} for utterance_id in utterance_ids])
