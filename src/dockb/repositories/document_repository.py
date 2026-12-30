"""Repository for persisting Document models to Neo4j."""

import logging
from typing import Any

from dockb.dialogue_quotes import stored_dialogue_quotes
from dockb.infrastructure.neo4j.base import BaseRepository
from dockb.infrastructure.neo4j.session_like import SessionLike
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import scene_breaks_from_pairs
from dockb.models.sentence import Sentence, sentence_from_record
from dockb.models.token import POS, Token, Type
from dockb.repositories.chapter_repository import SCENE_BREAKS_COLUMN
from dockb.repositories.passage_invalidation import delete_document_index
from dockb.repositories.token_formatting import token_formatting

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Write Cypher
# ---------------------------------------------------------------------------

_NEW_CYPHER = """
MERGE (d:Document {id: $document_id})
SET d.title = $title, d.author = $author, d.owner = $owner, d.title_key = toLower($title),
    d.narrative_perspective = $narrative_perspective, d.nightly_attribution = $nightly_attribution,
    d.nightly_pov_analysis = $nightly_pov_analysis,
    d.nightly_passage_index = $nightly_passage_index,
    d.nightly_voice_analysis = $nightly_voice_analysis,
    d.pov_suggestions = $pov_suggestions, d.dialogue_quotes = $dialogue_quotes,
    d.header_name = $header_name
WITH d
UNWIND $chapters AS ch
MERGE (chapter:Chapter {id: ch.id})
MERGE (chapter)-[r:PART_OF]->(d)
SET r.index = ch.index
"""

_CHANGED_CYPHER = _NEW_CYPHER + """
WITH d, COLLECT(ch.id) AS keep_ids
OPTIONAL MATCH (d)<-[r:PART_OF]-(orphan:Chapter)
WHERE NOT orphan.id IN keep_ids
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(orphan)
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
OPTIONAL MATCH (sb:SceneBreak)-[:PART_OF]->(orphan)
DETACH DELETE orphan, sb, p, u, s, t
"""

_DELETE_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (c:Chapter)-[:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(c)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
OPTIONAL MATCH (sb:SceneBreak)-[:PART_OF]->(c)
DETACH DELETE sb, u, t, s, p, c, d
"""

_LOAD_CYPHER = (
    """
MATCH (d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (c:Chapter)-[rc:PART_OF]->(d)
OPTIONAL MATCH (p:Paragraph)-[rp:PART_OF]->(c)
OPTIONAL MATCH (s:Sentence)-[rs:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[rt:PART_OF]->(s)
RETURN
  d.id AS document_id, d.title AS document_title, d.author AS document_author,
  d.narrative_perspective AS document_narrative_perspective,
  d.nightly_attribution AS document_nightly_attribution,
  d.nightly_pov_analysis AS document_nightly_pov_analysis,
  d.nightly_passage_index AS document_nightly_passage_index,
  d.nightly_voice_analysis AS document_nightly_voice_analysis,
  d.pov_suggestions AS document_pov_suggestions,
  d.dialogue_quotes AS document_dialogue_quotes,
  d.header_name AS document_header_name,
  c.id AS chapter_id, rc.index AS chapter_index,
  c.title AS chapter_title, c.act AS chapter_act, c.category AS chapter_category,
  c.first_name AS chapter_first_name, c.surname AS chapter_surname, c.middle_names AS chapter_middle_names,
  c.nicknames AS chapter_nicknames, c.age AS chapter_age, c.location AS chapter_location,
  c.gender AS chapter_gender, c.pov AS chapter_pov, """
    + SCENE_BREAKS_COLUMN
    + """,
  p.id AS paragraph_id, rp.index AS paragraph_index,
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
ORDER BY chapter_index, paragraph_index, sentence_index, token_index
"""
)

_LIST_ALL_CYPHER = """
MATCH (d:Document {owner: $owner})
RETURN d.id AS id, d.title AS title, d.author AS author,
       d.narrative_perspective AS narrative_perspective,
       d.nightly_attribution AS nightly_attribution,
       d.nightly_pov_analysis AS nightly_pov_analysis,
       d.nightly_passage_index AS nightly_passage_index,
       d.nightly_voice_analysis AS nightly_voice_analysis,
       d.pov_suggestions AS pov_suggestions,
       d.dialogue_quotes AS dialogue_quotes,
       d.header_name AS header_name
ORDER BY d.id
"""

_LOAD_SHELL_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (c:Chapter)-[r:PART_OF]->(d)
WITH d, c, r ORDER BY r.index
RETURN
  d.id AS document_id, d.title AS document_title, d.author AS document_author,
  d.narrative_perspective AS document_narrative_perspective,
  d.nightly_attribution AS document_nightly_attribution,
  d.nightly_pov_analysis AS document_nightly_pov_analysis,
  d.nightly_passage_index AS document_nightly_passage_index,
  d.nightly_voice_analysis AS document_nightly_voice_analysis,
  d.pov_suggestions AS document_pov_suggestions,
  d.dialogue_quotes AS document_dialogue_quotes,
  d.header_name AS document_header_name,
  c.id AS chapter_id
"""

_LOAD_ATTRS_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
RETURN d.id AS id, d.title AS title, d.author AS author,
       d.narrative_perspective AS narrative_perspective,
       d.nightly_attribution AS nightly_attribution,
       d.nightly_pov_analysis AS nightly_pov_analysis,
       d.nightly_passage_index AS nightly_passage_index,
       d.nightly_voice_analysis AS nightly_voice_analysis,
       d.pov_suggestions AS pov_suggestions,
       d.dialogue_quotes AS dialogue_quotes,
       d.header_name AS header_name
"""

_FIND_SUMMARY_CYPHER = """
MATCH (d:Document {id: $document_id})
RETURN d.id AS id, d.title AS title, d.owner AS owner
"""

_COUNT_WORDS_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (d)<-[:PART_OF]-(:Chapter)
      <-[:PART_OF]-(:Paragraph)
      <-[:PART_OF]-(:Sentence)
      <-[:PART_OF]-(t:Token)
WHERE t.type = 'word'
RETURN count(t) AS word_count
"""

# A document is unowned by the *absence* of the property. `neo4j/repair_empty_document_owners.cypher`
# exists to normalize the empty-string spelling of the same fact, and the second clause
# here matches it too: a document written by an older build with a default owner of ""
# belongs to nobody as surely as one missing the property, and listing it here is what
# lets an operator give it an account instead of leaving it unreachable forever.
_LIST_UNOWNED_CYPHER = """
MATCH (d:Document)
WHERE d.owner IS NULL OR d.owner = ''
RETURN d.id AS id, d.title AS title
ORDER BY d.id
"""

_ASSIGN_OWNER_CYPHER = """
MATCH (d:Document {id: $document_id})
SET d.owner = $owner
RETURN count(d) AS assigned
"""


class DocumentRepository(BaseRepository[Document]):  # pylint: disable=too-few-public-methods
    """Persists Document models to Neo4j."""

    @property
    def _new_cypher(self) -> str:
        return _NEW_CYPHER

    @property
    def _changed_cypher(self) -> str:
        return _CHANGED_CYPHER

    @property
    def _delete_cypher(self) -> str:
        return _DELETE_CYPHER

    def save(self, model: Document, *, session: SessionLike | None = None, **parent_ids: str) -> None:
        """Persist *model*, deleting the passage index of the chapters it loses while they can still be found."""
        if not model.dirty and model.state in (DataState.CHANGED, DataState.DELETED):
            kept = [chapter.id for chapter in model.chapters] if model.state is DataState.CHANGED else []
            delete_document_index(session or self._session, document_id=model.id, owner=model.owner, keep_chapter_ids=kept)
        super().save(model, session=session, **parent_ids)

    def _build_params(self, model: Document, **parent_ids: str) -> dict[str, Any]:
        return {
            "document_id": model.id,
            "title": model.title,
            "author": model.author,
            "owner": model.owner,
            "narrative_perspective": model.narrative_perspective,
            "nightly_attribution": model.nightly_attribution,
            "nightly_pov_analysis": model.nightly_pov_analysis,
            "nightly_passage_index": model.nightly_passage_index,
            "nightly_voice_analysis": model.nightly_voice_analysis,
            "pov_suggestions": model.pov_suggestions,
            "dialogue_quotes": model.dialogue_quotes,
            "header_name": model.header_name,
            "chapters": [{"id": ch.id, "index": i} for i, ch in enumerate(model.chapters)],
        }

    def list_all(self, owner: str) -> list[dict[str, Any]]:
        """Return each Document owned by *owner* as a dict of its id, title, author and settings.

        *owner* is an account id. A document with no owner — one created before
        ownership existed, or one imported without a stamp — is owned by nobody and
        so is returned to nobody; the admin CLI is what gives it an owner.
        """
        records = list(self._session.run(_LIST_ALL_CYPHER, {"owner": owner}))
        return [
            {
                "id": r["id"],
                "title": r["title"],
                "author": r["author"],
                "narrative_perspective": r.get("narrative_perspective") or "",
                "nightly_attribution": bool(r.get("nightly_attribution")),
                "nightly_pov_analysis": bool(r.get("nightly_pov_analysis")),
                "nightly_passage_index": bool(r.get("nightly_passage_index")),
                "nightly_voice_analysis": bool(r.get("nightly_voice_analysis")),
                "pov_suggestions": bool(r.get("pov_suggestions")),
                "dialogue_quotes": stored_dialogue_quotes(r.get("dialogue_quotes")),
                "header_name": str(r.get("header_name") or ""),
            }
            for r in records
        ]

    def find_summary(self, document_id: str) -> dict[str, str | None] | None:
        """Return ``{id, title, owner}`` for *document_id*, or None when it does not exist.

        The one read here that answers for a document the caller does not own, so it
        exists for the CLI and admin paths that must resolve a document before they can
        scope themselves to an account — ``dockb users assign`` reads a document's title
        (to find its markdown tree) and its current owner (to know which tree to move)
        before it can ask a scoped question. Nothing serving a request may use it: a
        request already knows who it is acting for, and an unscoped read is exactly the
        existence oracle every other method here refuses to be.

        ``owner`` is None for a document with no owner property, which is how a
        pre-ownership document reads: owned by nobody, not by an account called "".
        """
        records = list(self._session.run(_FIND_SUMMARY_CYPHER, {"document_id": document_id}))
        if not records:
            return None
        record = records[0]
        owner = record.get("owner")
        return {
            "id": str(record["id"]),
            "title": str(record["title"] or ""),
            "owner": str(owner) if owner else None,
        }

    def list_unowned(self) -> list[dict[str, str]]:
        """Return ``{id, title}`` for every Document that belongs to no account.

        These are the documents ``dockb users assign`` exists for: created before
        accounts owned manuscripts, or imported before an import stamped an owner. No
        account can list, open or delete one, so nothing but this command reaches them.
        """
        records = list(self._session.run(_LIST_UNOWNED_CYPHER, {}))
        return [{"id": r["id"], "title": r["title"] or ""} for r in records]

    def assign_owner(self, document_id: str, owner: str) -> bool:
        """Give *document_id* to *owner*, whoever held it before, and report whether it matched.

        Deliberately unscoped: moving ownership *is* the operation, so scoping the write
        to the previous owner would make a transfer impossible and scoping it to the new
        one would only work for documents nobody owns. Returns False when no document
        carries *document_id*, so a caller can tell a stamp from a document that was
        deleted underneath it.

        Ownership transfer is an administrative act with no counterpart in the editor,
        which is what keeps this write out of every request path.
        """
        records = list(self._session.run(_ASSIGN_OWNER_CYPHER, {"document_id": document_id, "owner": owner}))
        if not records:
            return False
        return int(records[0].get("assigned") or 0) > 0

    def count_words(self, document_id: str, owner: str) -> int | None:
        """Return the number of word tokens in *owner*'s document, or None when it is absent.

        Counts ``Token`` nodes whose ``type`` is ``'word'`` without hydrating the
        hierarchy: the Cypher match only walks the ``PART_OF`` edges and aggregates
        the matching tokens, so chapters, paragraphs, and sentences are never
        materialised. Returns None when *owner* owns no document with *id* — the same
        answer as an id that does not exist.
        """
        records = list(self._session.run(_COUNT_WORDS_CYPHER, {"document_id": document_id, "owner": owner}))
        if not records:
            return None
        return int(records[0].get("word_count") or 0)

    def load_attrs(self, id: str, owner: str) -> dict[str, Any] | None:  # pylint: disable=redefined-builtin
        """Return a Document's id, title, author and settings — nothing else.

        Deliberately reads only the ``Document`` node: no chapters, paragraphs,
        sentences or tokens. Callers that only need the attrs (for example the
        document settings dialog) should use this instead of ``load`` or
        ``load_shell``. Returns None when *owner* owns no document with *id*.
        """
        records = list(self._session.run(_LOAD_ATTRS_CYPHER, {"document_id": id, "owner": owner}))
        if not records:
            return None
        rec = records[0]
        return {
            "id": str(rec["id"]),
            "title": str(rec["title"]),
            "author": str(rec["author"]),
            "narrative_perspective": str(rec.get("narrative_perspective") or ""),
            "nightly_attribution": bool(rec.get("nightly_attribution")),
            "nightly_pov_analysis": bool(rec.get("nightly_pov_analysis")),
            "nightly_passage_index": bool(rec.get("nightly_passage_index")),
            "nightly_voice_analysis": bool(rec.get("nightly_voice_analysis")),
            "pov_suggestions": bool(rec.get("pov_suggestions")),
            "dialogue_quotes": stored_dialogue_quotes(rec.get("dialogue_quotes")),
            "header_name": str(rec.get("header_name") or ""),
        }

    def load_shell(self, id: str, owner: str) -> Document | None:  # pylint: disable=redefined-builtin
        """Load a Document's attrs and chapter ids from Neo4j — no paragraphs/sentences/tokens.

        The returned ``Document`` carries id-only ``Chapter`` stubs in
        relationship index order. Callers that only need the document's
        title (or the chapter id set) should prefer this over ``load``,
        which materializes the entire hierarchy. Returns None when *owner*
        owns no document with *id* — which is deliberately the same answer as when no
        such document exists, so an id belonging to someone else is not confirmable.
        """
        records = list(self._session.run(_LOAD_SHELL_CYPHER, {"document_id": id, "owner": owner}))
        if not records or records[0].get("document_id") is None:
            logger.debug("Document not found")
            return None

        first = records[0]
        document = Document(
            id=first["document_id"],
            title=str(first.get("document_title") or ""),
            author=str(first.get("document_author") or ""),
            owner=owner,
            narrative_perspective=str(first.get("document_narrative_perspective") or ""),
            nightly_attribution=bool(first.get("document_nightly_attribution")),
            nightly_pov_analysis=bool(first.get("document_nightly_pov_analysis")),
            nightly_passage_index=bool(first.get("document_nightly_passage_index")),
            nightly_voice_analysis=bool(first.get("document_nightly_voice_analysis")),
            pov_suggestions=bool(first.get("document_pov_suggestions")),
            dialogue_quotes=stored_dialogue_quotes(first.get("document_dialogue_quotes")),
            header_name=str(first.get("document_header_name") or ""),
            state=DataState.SYNC,
        )
        seen: set[str] = set()
        for rec in records:
            ch_id = rec.get("chapter_id")
            if ch_id is not None and ch_id not in seen:
                seen.add(ch_id)
                document.chapters.append(Chapter(id=ch_id, state=DataState.SYNC))
        return document

    def load(self, id: str, owner: str) -> Document | None:  # pylint: disable=redefined-builtin,too-many-locals
        """Load a Document and its full hierarchy from Neo4j.

        Returns None when *owner* owns no document with *id*, for the same
        reason ``load_shell`` does: an unowned id and an absent one are the same answer.
        """
        logger.debug("Load Document")
        records = list(self._session.run(_LOAD_CYPHER, {"document_id": id, "owner": owner}))
        if not records:
            logger.debug("Document not found")
            return None

        first = records[0]
        if first.get("document_id") is None:
            logger.debug("Document not found")
            return None

        # Count distinct entities from the flat result set
        ch_ids = {r["chapter_id"] for r in records if r.get("chapter_id")}
        p_ids = {r["paragraph_id"] for r in records if r.get("paragraph_id")}
        s_ids = {r["sentence_id"] for r in records if r.get("sentence_id")}
        t_ids = {r["token_id"] for r in records if r.get("token_id")}
        logger.debug(
            "Loaded Document: %d chapters, %d paragraphs, %d sentences, %d tokens",
            len(ch_ids),
            len(p_ids),
            len(s_ids),
            len(t_ids),
        )

        document = Document(
            id=first["document_id"],
            title=str(first.get("document_title") or ""),
            author=str(first.get("document_author") or ""),
            owner=owner,
            narrative_perspective=str(first.get("document_narrative_perspective") or ""),
            nightly_attribution=bool(first.get("document_nightly_attribution")),
            nightly_pov_analysis=bool(first.get("document_nightly_pov_analysis")),
            nightly_passage_index=bool(first.get("document_nightly_passage_index")),
            nightly_voice_analysis=bool(first.get("document_nightly_voice_analysis")),
            pov_suggestions=bool(first.get("document_pov_suggestions")),
            dialogue_quotes=stored_dialogue_quotes(first.get("document_dialogue_quotes")),
            header_name=str(first.get("document_header_name") or ""),
            state=DataState.SYNC,
        )

        seen_chapters: set[str] = set()
        seen_paragraphs: set[str] = set()
        seen_sentences: set[str] = set()
        current_chapter: Chapter | None = None
        current_paragraph: Paragraph | None = None
        current_sentence: Sentence | None = None

        for rec in records:
            ch_id = rec.get("chapter_id")
            if ch_id is not None and ch_id not in seen_chapters:
                seen_chapters.add(ch_id)
                current_chapter = Chapter(
                    id=ch_id,
                    title=rec.get("chapter_title") or "",
                    act=rec.get("chapter_act") or "",
                    category=rec.get("chapter_category") or "Chapter",
                    first_name=rec.get("chapter_first_name") or "",
                    surname=rec.get("chapter_surname") or "",
                    middle_names=list(rec.get("chapter_middle_names") or []),
                    nicknames=list(rec.get("chapter_nicknames") or []),
                    age=rec.get("chapter_age"),
                    location=rec.get("chapter_location") or "",
                    gender=rec.get("chapter_gender"),
                    pov=rec.get("chapter_pov") or "",
                    scene_breaks=scene_breaks_from_pairs(rec.get("chapter_scene_breaks")),
                    state=DataState.SYNC,
                )
                document.chapters.append(current_chapter)

            p_id = rec.get("paragraph_id")
            if p_id is not None and p_id not in seen_paragraphs:
                seen_paragraphs.add(p_id)
                current_paragraph = Paragraph(
                    id=p_id,
                    state=DataState.SYNC,
                    layout_kind=rec.get("paragraph_layout_kind") or "normal",
                    layout_variant=rec.get("paragraph_layout_variant") or "",
                    manual_speakers=list(rec.get("paragraph_manual_speakers") or []),
                )
                if current_chapter is not None:
                    current_chapter.paragraphs.append(current_paragraph)

            s_id = rec.get("sentence_id")
            if s_id is not None and s_id not in seen_sentences:
                seen_sentences.add(s_id)
                current_sentence = sentence_from_record(rec)
                if current_paragraph is not None:
                    current_paragraph.sentences.append(current_sentence)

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

        return document
