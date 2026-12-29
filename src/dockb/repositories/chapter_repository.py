"""Repository for persisting Chapter models to Neo4j."""

import logging
import re
from typing import Any, NamedTuple

from dockb.dialogue_quotes import DialogueQuotes, stored_dialogue_quotes
from dockb.infrastructure.neo4j.base import BaseRepository
from dockb.infrastructure.neo4j.retry import retry_transient_errors
from dockb.infrastructure.neo4j.session_like import SessionLike
from dockb.models.base import DataState
from dockb.models.chapter import Chapter, folded_name_words
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import scene_breaks_from_pairs
from dockb.models.sentence import Sentence, sentence_from_record
from dockb.models.token import POS, Token, Type
from dockb.repositories.passage_invalidation import delete_chapter_index, outdate_rearranged_passages
from dockb.repositories.token_formatting import token_formatting

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Write Cypher
# ---------------------------------------------------------------------------

_PARAGRAPH_UNWIND_CYPHER = """
WITH c
UNWIND $paragraphs AS p
MERGE (para:Paragraph {id: p.id})
MERGE (para)-[r:PART_OF]->(c)
SET r.index = p.index
"""

_NEW_CYPHER = f"""
MATCH (d:Document {{id: $document_id, owner: $owner}})
MERGE (c:Chapter {{id: $chapter_id}})
SET c.title = $title, c.act = $act, c.category = $category, c.title_key = toLower($title), c.document_id = $document_id
SET c.first_name = $first_name, c.surname = $surname, c.middle_names = $middle_names,
    c.nicknames = $nicknames, c.age = $age, c.location = $location, c.gender = $gender, c.pov = $pov
MERGE (c)-[rc:PART_OF]->(d)
SET rc.index = $index
WITH d, c
OPTIONAL MATCH (other:Chapter)-[er:PART_OF]->(d)
WHERE other.id <> c.id AND er.index >= $index
WITH c, collect(er) AS later_rels
FOREACH (e IN later_rels | SET e.index = e.index + 1)
{_PARAGRAPH_UNWIND_CYPHER}
"""

# A paragraph that has moved to another chapter only loses its link to this one.
_CHANGED_CYPHER = f"""
MATCH (d:Document {{id: $document_id, owner: $owner}})
MERGE (c:Chapter {{id: $chapter_id}})
SET c.title = $title, c.act = $act, c.category = $category, c.title_key = toLower($title), c.document_id = $document_id
SET c.first_name = $first_name, c.surname = $surname, c.middle_names = $middle_names,
    c.nicknames = $nicknames, c.age = $age, c.location = $location, c.gender = $gender, c.pov = $pov
MERGE (c)-[:PART_OF]->(d)
{_PARAGRAPH_UNWIND_CYPHER}
WITH c, COLLECT(p.id) AS keep_ids
OPTIONAL MATCH (c)<-[r:PART_OF]-(orphan:Paragraph)
WHERE NOT orphan.id IN keep_ids
DELETE r
WITH CASE WHEN EXISTS {{ (orphan)-[:PART_OF]->(:Chapter) }} THEN null ELSE orphan END AS orphan
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(orphan)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(orphan)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
DETACH DELETE orphan, u, s, t
"""

# A scene break hangs on its chapter and points at the paragraph it stands before. It takes no place in the
# paragraphs' PART_OF index, because readers of that index take it as a paragraph's position.
_SCENE_BREAKS_CYPHER = """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (gone:SceneBreak)-[:PART_OF]->(c)
WHERE NOT gone.id IN [b IN $scene_breaks | b.id]
DETACH DELETE gone
WITH DISTINCT c
UNWIND $scene_breaks AS b
MATCH (p:Paragraph {id: b.before})-[:PART_OF]->(c)
MERGE (sb:SceneBreak {id: b.id})
MERGE (sb)-[:PART_OF]->(c)
WITH sb, p
OPTIONAL MATCH (sb)-[moved:PRECEDES]->(other:Paragraph)
WHERE other.id <> p.id
DELETE moved
WITH DISTINCT sb, p
MERGE (sb)-[:PRECEDES]->(p)
"""

_DELETE_CYPHER = """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (p:Paragraph)-[:PART_OF]->(c)
OPTIONAL MATCH (s:Sentence)-[:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[:PART_OF]->(s)
OPTIONAL MATCH (u:Utterance)-[:PART_OF]->(p)
OPTIONAL MATCH (sb:SceneBreak)-[:PART_OF]->(c)
DETACH DELETE sb, u, t, s, p, c
"""

SCENE_BREAKS_COLUMN = """COLLECT {
    MATCH (sb:SceneBreak)-[:PART_OF]->(c), (sb)-[:PRECEDES]->(before:Paragraph)-[:PART_OF]->(c)
    RETURN [sb.id, before.id]
  } AS chapter_scene_breaks"""

_REORDER_CYPHER = """
UNWIND $entries AS entry
MATCH (d:Document {id: $document_id, owner: $owner})<-[r:PART_OF]-(c:Chapter {id: entry.id})
SET r.index = entry.index
"""

_FIND_CHARACTER_ID_BY_TITLE_CYPHER = """
MATCH (c:Chapter {title_key: toLower($title), category: 'Character'})-[r:PART_OF]->(d:Document {id: $document_id, owner: $owner})
RETURN c.id AS id
LIMIT 1
"""

_FIND_CHARACTER_TITLE_CYPHER = """
MATCH (c:Chapter {id: $pov_id, category: 'Character'})-[r:PART_OF]->(d:Document {id: $document_id, owner: $owner})
RETURN c.title AS title
LIMIT 1
"""

# Character-name matching: nickname, first name, surname, then the full name.
# Callers pass already-split words; hyphens are treated as word separators so
# "Jer-bear" and "Jer bear" reach the same query.
# The "perhaps you meant" pass: the typed text (at least three characters,
# enforced by the service) sitting inside any of a character's names.
_SUGGEST_CYPHER = """
MATCH (c:Chapter {category: 'Character'})-[r:PART_OF]->(d:Document {id: $document_id, owner: $owner})
WHERE toLower(c.first_name) CONTAINS $text
   OR toLower(c.surname) CONTAINS $text
   OR toLower(c.first_name + ' ' + c.surname) CONTAINS $text
   OR any(n IN c.nicknames WHERE toLower(n) CONTAINS $text)
RETURN c.id AS id, c.title AS title
LIMIT 1
"""

_LIST_CHARACTER_NAMES_CYPHER = """
MATCH (c:Chapter {category: 'Character'})-[r:PART_OF]->(d:Document {id: $document_id, owner: $owner})
RETURN c.first_name AS first_name, c.surname AS surname,
       coalesce(c.middle_names, []) AS middle_names,
       coalesce(c.nicknames, []) AS nicknames
"""

_LIST_CHARACTERS_CYPHER = """
MATCH (c:Chapter {category: 'Character'})-[r:PART_OF]->(d:Document {id: $document_id, owner: $owner})
RETURN c.id AS id, c.title AS title,
       c.first_name AS first_name, c.surname AS surname,
       coalesce(c.middle_names, []) AS middle_names,
       coalesce(c.nicknames, []) AS nicknames,
       c.gender AS gender
ORDER BY r.index
"""

# A paragraph is a candidate when its first word is "Role" or "Occupation"; its
# sentences are rebuilt from their tokens and joined by a space, so a line of
# several sentences reads as one.
_CHARACTER_DESCRIPTIONS_CYPHER = """
MATCH (c:Chapter {category: 'Character'})-[rc:PART_OF]->(:Document {id: $document_id, owner: $owner})
MATCH (p:Paragraph)-[rp:PART_OF]->(c)
WHERE EXISTS {
  MATCH (lead:Token)-[:PART_OF {index: 0}]->(:Sentence)-[:PART_OF {index: 0}]->(p)
  WHERE toLower(lead.text) IN ['role', 'occupation']
}
WITH DISTINCT c, rc, p, rp
MATCH (s:Sentence)-[rs:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[rt:PART_OF]->(s)
WITH c, rc, p, rp, s, rs, t ORDER BY rs.index, rt.index
WITH c, rc, p, rp, rs, rTrim(reduce(txt = "", t IN collect(t) | txt + coalesce(t.text, "") + coalesce(t.trailing_ws, ""))) AS sentence
ORDER BY rs.index
WITH c, rc, rp, collect(sentence) AS sentences
RETURN c.id AS id, reduce(txt = "", i IN range(0, size(sentences) - 1) |
  CASE WHEN i = 0 THEN sentences[i] ELSE txt + " " + sentences[i] END) AS text
ORDER BY rc.index, rp.index
"""

_DESCRIPTION_LABEL_RE = re.compile(r"\s*(role in story|occupation)\s*:(.*)", re.IGNORECASE | re.DOTALL)
_DESCRIPTION_FIELDS = {"role in story": "role", "occupation": "occupation"}

_RETITLE_CYPHER = """
UNWIND $entries AS entry
MATCH (d:Document {id: $document_id, owner: $owner})<-[r:PART_OF]-(c:Chapter {id: entry.id})
SET c.title = entry.title, c.title_key = toLower(entry.title)
"""

_CLEAR_TITLE_KEYS_CYPHER = """
UNWIND $entries AS entry
MATCH (d:Document {id: $document_id, owner: $owner})<-[r:PART_OF]-(c:Chapter {id: entry.id})
SET c.title_key = c.id
"""

# ---------------------------------------------------------------------------
# Read Cypher
# ---------------------------------------------------------------------------

_LIST_BY_DOCUMENT_CYPHER = """
MATCH (c:Chapter)-[r:PART_OF]->(d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (pov:Chapter {id: c.pov})
RETURN c.id AS id, c.title AS title, c.act AS act, c.category AS category, r.index AS index, pov.title AS pov
ORDER BY r.index
"""

# A word is a word or number token, or an untyped token holding a letter (such as
# "O’Donnell"), except the contraction pieces spaCy splits off ("n’t", "’s", "’ll"),
# which belong to the word before them.
# A paragraph's text is rebuilt the way the paragraph search rebuilds it:
# tokens joined by the whitespace each carries, sentences right-trimmed and
# joined by a newline, so a phrase may run across sentences but not paragraphs.
_MATCHING_PARAGRAPHS_CYPHER = """
MATCH (c:Chapter)-[rc:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE coalesce(c.category, 'Chapter') <> 'Character'
MATCH (p:Paragraph)-[rp:PART_OF]->(c)
MATCH (s:Sentence)-[rs:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[rt:PART_OF]->(s)
WITH c, rc, p, rp, s, rs, t ORDER BY rs.index, rt.index
WITH c, rc, p, rp, rs, rTrim(reduce(txt = "", t IN collect(t) | txt + coalesce(t.text, "") + coalesce(t.trailing_ws, ""))) AS sentence
ORDER BY rs.index
WITH c, rc, p, rp, collect(sentence) AS sentences
WITH c, rc, p, rp, reduce(txt = "", i IN range(0, size(sentences) - 1) |
  CASE WHEN i = 0 THEN sentences[i] ELSE txt + "\n" + sentences[i] END) AS text
WHERE text =~ $pattern
"""

_WORD_MATCH_CYPHER = _MATCHING_PARAGRAPHS_CYPHER + """
RETURN DISTINCT c.id AS id, rc.index AS index
ORDER BY index
"""

_PARAGRAPH_MATCH_CYPHER = _MATCHING_PARAGRAPHS_CYPHER + """
RETURN c.id AS chapter_id, c.title AS chapter_title, rc.index AS chapter_index, p.id AS id, rp.index AS index
ORDER BY chapter_index, index
"""

_SENTENCE_TOKENS_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (s:Sentence)-[rs:PART_OF]->(p:Paragraph)-[rp:PART_OF]->(c:Chapter)-[rc:PART_OF]->(d)
WHERE coalesce(c.category, 'Chapter') <> 'Character'
OPTIONAL MATCH (t:Token)-[r:PART_OF]->(s)
OPTIONAL MATCH (t)-[:NAMES]->(named:Chapter)
WITH c, rc, p, rp, s, rs, t, r, named ORDER BY r.index
WITH c, rc, p, rp, s, rs, collect(CASE WHEN t IS NULL THEN null ELSE [t.text, t.trailing_ws, t.pos, named.id] END) AS tokens
RETURN c.id AS chapter_id, p.id AS paragraph_id, tokens
ORDER BY rc.index, chapter_id, rp.index, paragraph_id, rs.index
"""

_LIST_FOR_DISPLAY_CYPHER = """
MATCH (c:Chapter)-[r:PART_OF]->(d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (pov:Chapter {id: c.pov})
RETURN c.id AS id, c.title AS title, c.act AS act, c.category AS category, r.index AS index,
  pov.title AS pov, pov.id AS pov_id,
  c.first_name AS first_name, c.surname AS surname, c.nicknames AS nicknames,
  COLLECT { MATCH (c)-[:MENTIONS]->(mentioned:Chapter {category: 'Character'}) RETURN mentioned.id } AS mentions,
  COUNT {
    MATCH (t:Token)-[:PART_OF]->(:Sentence)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(c)
    WHERE t.type IN ['word', 'number']
       OR (t.type = '' AND t.text =~ '.*\\p{L}.*'
           AND NOT t.text =~ "^['’].*" AND NOT toLower(t.text) IN ["n’t", "n't"])
  } AS word_count
ORDER BY r.index
"""

_FIND_DOCUMENT_CYPHER = """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
RETURN d.id AS document_id
"""

_FIND_DIALOGUE_QUOTES_CYPHER = """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
RETURN d.dialogue_quotes AS dialogue_quotes
"""

_FIND_NARRATIVE_CONTEXT_CYPHER = """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (pov:Chapter {id: c.pov, category: 'Character'})-[:PART_OF]->(d)
RETURN d.id AS document_id, d.narrative_perspective AS narrative_perspective, d.nightly_pov_analysis AS nightly_pov_analysis,
  d.pov_suggestions AS pov_suggestions, pov.id AS pov_character_id,
  pov {.title, .first_name, .surname, .nicknames, .gender} AS pov_character
"""

_LOAD_CYPHER = (
    """
MATCH (c:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (p:Paragraph)-[rp:PART_OF]->(c)
OPTIONAL MATCH (s:Sentence)-[rs:PART_OF]->(p)
OPTIONAL MATCH (t:Token)-[rt:PART_OF]->(s)
RETURN
  c.id AS chapter_id, c.title AS chapter_title, c.act AS chapter_act, c.category AS chapter_category,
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
ORDER BY paragraph_index, sentence_index, token_index
"""
)


class SentenceTokens(NamedTuple):
    """One sentence's tokens and where the sentence stands.

    A token is its text, trailing whitespace, part of speech, and the id of the
    character its NAMES link points at.
    """

    chapter_id: str
    paragraph_id: str
    tokens: list[list[str | None]]


class ChapterRepository(BaseRepository[Chapter]):
    """Persists Chapter models to Neo4j."""

    @property
    def _new_cypher(self) -> str:
        return _NEW_CYPHER

    @property
    def _changed_cypher(self) -> str:
        return _CHANGED_CYPHER

    @property
    def _delete_cypher(self) -> str:
        return _DELETE_CYPHER

    def save(self, model: Chapter, *, session: SessionLike | None = None, **parent_ids: str) -> None:
        """Persist *model*, then its scene breaks, which need its paragraphs in the graph first.

        The passage index is corrected before the write, while the paragraphs that it removes can still be found.
        """
        if not model.dirty:
            self._correct_passage_index(model, session or self._session, parent_ids["owner"])
        super().save(model, session=session, **parent_ids)
        if model.state in (DataState.NEW, DataState.CHANGED):
            (session or self._session).run(
                _SCENE_BREAKS_CYPHER,
                {
                    "chapter_id": model.id,
                    "owner": parent_ids["owner"],
                    "scene_breaks": [{"id": scene.id, "before": scene.before_paragraph_id} for scene in model.scene_breaks],
                },
            )

    @staticmethod
    def _correct_passage_index(model: Chapter, session: SessionLike, owner: str) -> None:
        if model.state is DataState.CHANGED:
            outdate_rearranged_passages(session, chapter_id=model.id, paragraph_ids=[p.id for p in model.paragraphs], owner=owner)
        elif model.state is DataState.DELETED:
            delete_chapter_index(session, chapter_id=model.id, owner=owner)

    def _build_params(self, model: Chapter, **parent_ids: str) -> dict[str, Any]:
        return {
            "document_id": parent_ids["document_id"],
            "owner": parent_ids["owner"],
            "chapter_id": model.id,
            "title": model.title,
            "act": model.act,
            "category": model.category,
            "index": int(parent_ids.get("index", "0")),
            "first_name": model.first_name,
            "surname": model.surname,
            "middle_names": list(model.middle_names),
            "nicknames": list(model.nicknames),
            "age": model.age,
            "location": model.location,
            "gender": model.gender,
            "pov": model.pov,
            "paragraphs": [{"id": p.id, "index": i} for i, p in enumerate(model.paragraphs)],
        }

    def list_by_document(self, document_id: str, owner: str) -> list[dict[str, str | int]]:
        """Return ``[{id, title, act, category, index}]`` summaries for chapters of *document_id*.

        A document *owner* does not own yields the same empty list as one with no
        chapters, so its existence is not confirmable from here.
        """
        records = list(self._session.run(_LIST_BY_DOCUMENT_CYPHER, {"document_id": document_id, "owner": owner}))
        return [
            {
                "id": r["id"],
                "title": r.get("title") or "",
                "act": r.get("act") or "",
                "category": r.get("category") or "Chapter",
                "index": r.get("index") or 0,
                "pov": r.get("pov") or "",
            }
            for r in records
        ]

    def find_chapters_matching(self, document_id: str, pattern: str, owner: str) -> list[str]:
        """The ids of *owner*'s manuscript chapters with a paragraph whose text matches *pattern*, in order."""
        records = self._session.run(_WORD_MATCH_CYPHER, {"document_id": document_id, "owner": owner, "pattern": pattern})
        return [str(record["id"]) for record in records]

    def find_paragraphs_matching(self, document_id: str, pattern: str, owner: str) -> list[dict[str, Any]]:
        """The paragraphs that :meth:`find_chapters_matching` matches, in reading order, each with its chapter."""
        records = self._session.run(_PARAGRAPH_MATCH_CYPHER, {"document_id": document_id, "owner": owner, "pattern": pattern})
        return [
            {
                "chapter_id": str(record["chapter_id"]),
                "chapter_title": str(record.get("chapter_title") or ""),
                "chapter_index": int(record.get("chapter_index") or 0),
                "id": str(record["id"]),
                "index": int(record.get("index") or 0),
            }
            for record in records
        ]

    def list_sentence_tokens(self, document_id: str, owner: str) -> list[SentenceTokens] | None:
        """Each sentence of the manuscript chapters, in reading order, or None when *owner* owns no such document."""
        records = list(self._session.run(_SENTENCE_TOKENS_CYPHER, {"document_id": document_id, "owner": owner}))
        if not records:
            return None
        return [
            SentenceTokens(str(record["chapter_id"]), str(record["paragraph_id"]), record["tokens"])
            for record in records
            if record["tokens"]
        ]

    def list_for_display(self, document_id: str, owner: str) -> list[dict[str, object]]:
        """Return the editor's chapter list rows: the summary plus ``pov_id``, ``word_count`` and ``mentions``.

        A character row also carries ``first_name``, ``surname`` and ``nicknames``, so the
        editor's search can tell that a typed word names that character.

        ``mentions`` holds the character chapter ids of the chapter's MENTIONS rollup.
        Counting words reads every token of the document, which is why the other
        callers of :meth:`list_by_document` do not use this.
        """
        records = list(self._session.run(_LIST_FOR_DISPLAY_CYPHER, {"document_id": document_id, "owner": owner}))
        return [
            {
                "id": r["id"],
                "title": r.get("title") or "",
                "act": r.get("act") or "",
                "category": r.get("category") or "Chapter",
                "index": r.get("index") or 0,
                "pov": r.get("pov") or "",
                "pov_id": r.get("pov_id") or "",
                "word_count": r.get("word_count") or 0,
                "mentions": list(r.get("mentions") or []),
                "first_name": r.get("first_name") or "",
                "surname": r.get("surname") or "",
                "nicknames": list(r.get("nicknames") or []),
            }
            for r in records
        ]

    def find_document_id(self, chapter_id: str, owner: str) -> str | None:
        """Return the owning document's id, or None when the chapter is orphaned or not owned.

        Scoped like every other read here: a chapter belonging to another account
        resolves to no document, which is what stops its file being written under the
        wrong account's tree.
        """
        records = list(self._session.run(_FIND_DOCUMENT_CYPHER, {"chapter_id": chapter_id, "owner": owner}))
        if not records:
            return None
        return str(records[0].get("document_id")) if records[0].get("document_id") is not None else None

    def find_dialogue_quotes(self, chapter_id: str, owner: str) -> DialogueQuotes:
        """Return the kind of quote the chapter's document puts its dialogue in."""
        records = list(self._session.run(_FIND_DIALOGUE_QUOTES_CYPHER, {"chapter_id": chapter_id, "owner": owner}))
        return stored_dialogue_quotes(records[0].get("dialogue_quotes") if records else None)

    def find_narrative_context(self, chapter_id: str, owner: str) -> dict[str, Any] | None:
        """Return the document's id and point-of-view settings, and the chapter's ``pov_character`` with its id.

        The perspective is empty and the character None when the writer has not chosen one.
        The answer is None when *owner* has no such chapter.
        """
        records = list(self._session.run(_FIND_NARRATIVE_CONTEXT_CYPHER, {"chapter_id": chapter_id, "owner": owner}))
        if not records:
            return None
        return {
            "document_id": records[0].get("document_id"),
            "narrative_perspective": str(records[0].get("narrative_perspective") or ""),
            "pov_character_id": records[0].get("pov_character_id"),
            "pov_character": records[0].get("pov_character"),
            "nightly_pov_analysis": bool(records[0].get("nightly_pov_analysis")),
            "pov_suggestions": bool(records[0].get("pov_suggestions")),
        }

    def find_characters_containing(self, document_id: str, text: str, owner: str) -> list[dict[str, str]]:
        """Return the Character chapters whose names contain *text*, best first.

        The "perhaps you meant" pass behind a failed pov match: the typed text
        (the service enforces at least three characters) sits inside a first
        name, a surname, the first-and-surname pair, or a nickname.
        """
        return [
            {"id": str(record["id"]), "title": str(record["title"])}
            for record in self._session.run(
                _SUGGEST_CYPHER,
                {"document_id": document_id, "text": text.lower(), "owner": owner},
            )
        ]

    def list_character_names(self, document_id: str, owner: str) -> list[str]:
        """Return every name part of *document_id*'s Character chapters.

        The parts are the first name, middle names, surname and nicknames; the
        proofreading glossary accepts them as words so a character whose name looks
        like a misspelling is not flagged.
        """
        names: dict[str, str] = {}
        records = self._session.run(
            _LIST_CHARACTER_NAMES_CYPHER,
            {"document_id": document_id, "owner": owner},
        )
        for record in records:
            parts = [
                record.get("first_name"),
                record.get("surname"),
                *(record.get("middle_names") or []),
                *(record.get("nicknames") or []),
            ]
            for part in parts:
                if not isinstance(part, str):
                    continue
                word = part.strip()
                if word:
                    names.setdefault(word.casefold(), word)
        return [names[key] for key in sorted(names)]

    def list_characters(self, document_id: str, owner: str) -> list[Chapter]:
        """Return *document_id*'s Character chapters as id-only, name-bearing stubs.

        Each chapter carries its title and name fields (first name, middle names,
        surname, nicknames) but no paragraphs — enough for the mention pipeline to
        build its name index without loading the whole document.
        """
        records = self._session.run(
            _LIST_CHARACTERS_CYPHER,
            {"document_id": document_id, "owner": owner},
        )
        characters: list[Chapter] = []
        for record in records:
            characters.append(
                Chapter(
                    id=str(record["id"]),
                    title=str(record.get("title") or ""),
                    category="Character",
                    first_name=str(record.get("first_name") or ""),
                    surname=str(record.get("surname") or ""),
                    middle_names=list(record.get("middle_names") or []),
                    nicknames=list(record.get("nicknames") or []),
                    gender=record.get("gender"),
                    state=DataState.SYNC,
                )
            )
        return characters

    def character_descriptions(self, document_id: str, owner: str) -> dict[str, dict[str, str]]:
        """Each character's ``role`` and ``occupation``: the text after "Role in Story:" and "Occupation:".

        A field comes from the first paragraph of the character chapter that
        starts with its label, ignoring case. A character with neither is left out.
        """
        descriptions: dict[str, dict[str, str]] = {}
        for record in self._session.run(_CHARACTER_DESCRIPTIONS_CYPHER, {"document_id": document_id, "owner": owner}):
            match = _DESCRIPTION_LABEL_RE.match(str(record["text"]))
            if match is None:
                continue
            value = match.group(2).strip()
            if value:
                descriptions.setdefault(str(record["id"]), {}).setdefault(_DESCRIPTION_FIELDS[match.group(1).lower()], value)
        return descriptions

    def reorder(self, document_id: str, ordered_ids: list[str], owner: str) -> None:
        """Rewrite the chapters' PART_OF `index` to match their position in *ordered_ids*."""
        entries = [{"id": chapter_id, "index": i} for i, chapter_id in enumerate(ordered_ids)]
        self._session.run(_REORDER_CYPHER, {"document_id": document_id, "owner": owner, "entries": entries})

    def find_character_id_by_title(self, document_id: str, title: str, owner: str) -> str | None:
        """Return the id of *document_id*'s Character chapter titled *title*, or None.

        The title matches case-insensitively through ``title_key``. Scoped to
        the same document, so a POV can only ever name a character of its own book.
        """
        records = list(
            self._session.run(
                _FIND_CHARACTER_ID_BY_TITLE_CYPHER,
                {"document_id": document_id, "title": title, "owner": owner},
            )
        )
        if not records:
            return None
        return str(records[0].get("id")) if records[0].get("id") is not None else None

    def find_character_title(self, document_id: str, pov_id: str, owner: str) -> str | None:
        """Return *pov_id*'s Character chapter title within *document_id*, or None when it dangles.

        A pov id pointing at a chapter of another document, a manuscript chapter,
        or nothing at all all read the same: unresolvable.
        """
        records = list(
            self._session.run(
                _FIND_CHARACTER_TITLE_CYPHER,
                {"document_id": document_id, "pov_id": pov_id, "owner": owner},
            )
        )
        if not records:
            return None
        return str(records[0].get("title")) if records[0].get("title") is not None else None

    def find_character_by_name(self, document_id: str, words: list[str], owner: str) -> dict[str, str] | None:
        """Return the Character chapter *words* name, or None when none does.

        Words are matched in nickname, first-name, surname, full-name order, and
        within one kind in chapter order. Hyphenated names match the same word list
        as spaced names, and accents are ignored on both sides.
        """
        wanted = folded_name_words(" ".join(words))
        if not wanted:
            return None
        characters = self.list_characters(document_id, owner)
        for names_of_kind in (
            lambda character: character.nicknames,
            lambda character: [character.first_name],
            lambda character: [character.surname],
            lambda character: [" ".join([character.first_name, *character.middle_names, character.surname])],
        ):
            for character in characters:
                if any(folded_name_words(name) == wanted for name in names_of_kind(character)):
                    return {"id": str(character.id), "title": character.title}
        return None

    def retitle(self, document_id: str, entries: list[dict[str, str]], owner: str) -> None:
        """Rewrite the chapters' `title`/`title_key` to their entry's title, in one transaction.

        The renumbered chapters' `title_key` is first cleared to their id — unique
        per chapter — before the final titles land, because the
        (``document_id``, ``title_key``) uniqueness constraint is checked the
        moment a row lands: renumbering through each other (``Opening 5`` →
        ``Opening 2`` while ``Opening 2`` → ``Opening 3``) would otherwise
        transiently collide with the chapter that has not moved yet. Both
        statements run in one transaction, so a failure leaves every title as
        it was.
        """
        params = {"document_id": document_id, "owner": owner, "entries": entries}

        def clear_then_retitle() -> None:
            with self._session.begin_transaction(metadata={"owner": owner}) as tx:
                tx.run(_CLEAR_TITLE_KEYS_CYPHER, params)
                tx.run(_RETITLE_CYPHER, params)

        retry_transient_errors(clear_then_retitle)

    def load(self, chapter_id: str, owner: str) -> Chapter | None:  # pylint: disable=too-many-locals
        """Load a Chapter and its full child hierarchy from Neo4j.

        Returns None when no chapter with *chapter_id* hangs under a document *owner*
        owns — the same answer as when no such chapter exists at all, so a chapter id
        belonging to another account is not confirmable.
        """
        logger.debug("Load Chapter %s", chapter_id)
        records = list(self._session.run(_LOAD_CYPHER, {"chapter_id": chapter_id, "owner": owner}))
        if not records:
            return None

        first = records[0]
        if first.get("chapter_id") is None:
            return None

        chapter = Chapter(
            id=first["chapter_id"],
            title=first.get("chapter_title") or "",
            act=first.get("chapter_act") or "",
            category=first.get("chapter_category") or "Chapter",
            first_name=first.get("chapter_first_name") or "",
            surname=first.get("chapter_surname") or "",
            middle_names=list(first.get("chapter_middle_names") or []),
            nicknames=list(first.get("chapter_nicknames") or []),
            age=first.get("chapter_age"),
            location=first.get("chapter_location") or "",
            gender=first.get("chapter_gender"),
            pov=first.get("chapter_pov") or "",
            scene_breaks=scene_breaks_from_pairs(first.get("chapter_scene_breaks")),
            state=DataState.SYNC,
        )

        seen_paragraphs: set[str] = set()
        seen_sentences: set[str] = set()
        current_paragraph: Paragraph | None = None
        current_sentence: Sentence | None = None

        for rec in records:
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
                chapter.paragraphs.append(current_paragraph)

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

        logger.debug("Loaded Chapter: %d paragraphs", len(chapter.paragraphs))
        return chapter
