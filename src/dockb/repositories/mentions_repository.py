"""The MENTIONS cache's repository: the four paragraph states and their writes.

A paragraph's mention verdicts live as `MENTIONS` relationships to the
character chapters they name, plus a `mentions_checked_at` stamp that
distinguishes "checked and none" from "never asked". The states the pipeline
asks for:

1. never evaluated — no stamp;
2. evaluated, no mentions — stamp set, no MENTIONS;
3. valid MENTIONS — stamp set, MENTIONS with `stale` absent or false;
4. invalidated — stamp set, MENTIONS with `stale: true` (kept until re-judged).

Invalidation marks rather than deletes: a stale relationship keeps its old
verdict visible until the evaluator replaces it.
"""

from __future__ import annotations

from typing import Any

from dockb.infrastructure.neo4j.session_like import SessionLike

_CHAPTER_STATES_CYPHER = """
MATCH (p:Paragraph)-[pr:PART_OF]->(ch:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (p)-[m:MENTIONS]->(target:Chapter)
WITH p, pr.index AS index,
     collect(CASE WHEN target IS NULL THEN null ELSE {character_id: target.id, stale: coalesce(m.stale, false)} END) AS mentions
RETURN
  p.id AS id,
  index,
  p.mentions_checked_at AS checked_at,
  mentions
"""

_CHAPTER_VERDICTS_CYPHER = """
MATCH (p:Paragraph)-[pr:PART_OF]->(ch:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (p)-[m:MENTIONS]->(target:Chapter)
WITH p.id AS id,
     collect(CASE WHEN target IS NULL THEN null ELSE {
         character_id: target.id,
         method: coalesce(m.method, "name"),
         confidence: coalesce(m.confidence, 1.0),
         stale: coalesce(m.stale, false)
     } END) AS mentions
RETURN id, mentions
"""

_DOCUMENT_STATES_CYPHER = """
MATCH (p:Paragraph)-[pr:PART_OF]->(ch:Chapter)-[:PART_OF]->(d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (p)-[m:MENTIONS]->(target:Chapter)
WITH p, pr.index AS index,
     collect(CASE WHEN target IS NULL THEN null ELSE {character_id: target.id, stale: coalesce(m.stale, false)} END) AS mentions
RETURN
  p.id AS id,
  index,
  p.mentions_checked_at AS checked_at,
  mentions
"""

_CHAPTER_MARK_STALE_CYPHER = """
MATCH (ch:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (ch)-[cm:MENTIONS]->()
WITH ch, collect(cm) AS chapter_rels
FOREACH (cm IN chapter_rels | SET cm.stale = true)
MATCH (p:Paragraph)-[pr:PART_OF]->(ch)
OPTIONAL MATCH (p)-[m:MENTIONS]->()
WITH p, collect(m) AS rels
FOREACH (m IN rels | SET m.stale = true)
WITH p, rels
WHERE size(rels) = 0 AND p.mentions_checked_at IS NOT NULL
SET p.mentions_checked_at = null
"""

_DOCUMENT_MARK_STALE_CYPHER = """
MATCH (ch:Chapter)-[:PART_OF]->(d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (ch)-[cm:MENTIONS]->()
WITH ch, collect(cm) AS chapter_rels
FOREACH (cm IN chapter_rels | SET cm.stale = true)
MATCH (p:Paragraph)-[pr:PART_OF]->(ch)
OPTIONAL MATCH (p)-[m:MENTIONS]->()
WITH p, collect(m) AS rels
FOREACH (m IN rels | SET m.stale = true)
WITH p, rels
WHERE size(rels) = 0 AND p.mentions_checked_at IS NOT NULL
SET p.mentions_checked_at = null
"""

_MARK_NAMES_STALE_CYPHER = """
MATCH (d:Document {id: $document_id, owner: $owner})<-[:PART_OF]-(:Chapter {category: 'Chapter'})<-[:PART_OF]-(p:Paragraph)
MATCH (p)<-[:PART_OF]-(:Sentence)<-[:PART_OF]-(t:Token)
WITH p, collect(DISTINCT toLower(t.text)) AS words,
     collect(DISTINCT CASE WHEN t.pos = 'PROPN' OR t.text =~ '\\p{Lu}.*' THEN toLower(t.text) END) AS possible_names
WITH p, [name IN $names WHERE name.words[0] IN possible_names AND all(word IN name.words WHERE word IN words)] AS found
OPTIONAL MATCH (p)-[m:MENTIONS]->(c:Chapter)
WITH p, found, collect(
  CASE WHEN any(name IN found WHERE c.id IN name.character_ids) THEN m END
) AS outdated
WHERE size(found) > 0 OR size(outdated) > 0
FOREACH (m IN outdated | SET m.stale = true)
WITH p, outdated
WHERE size(outdated) = 0
SET p.mentions_checked_at = null
"""

_CHAPTER_RESET_CYPHER = """
MATCH (p:Paragraph)-[pr:PART_OF]->(ch:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (p)-[m:MENTIONS]->()
DELETE m
WITH DISTINCT p
OPTIONAL MATCH (p)<-[:PART_OF]-(:Sentence)<-[:PART_OF]-(:Token)-[n:NAMES|REFERS_TO]->()
DELETE n
WITH DISTINCT p
SET p.mentions_checked_at = null, p.attribution_hash = null
"""

_DOCUMENT_RESET_CYPHER = """
MATCH (p:Paragraph)-[pr:PART_OF]->(ch:Chapter)-[:PART_OF]->(d:Document {id: $document_id, owner: $owner})
OPTIONAL MATCH (p)-[m:MENTIONS]->()
DELETE m
WITH DISTINCT p
OPTIONAL MATCH (p)<-[:PART_OF]-(:Sentence)<-[:PART_OF]-(:Token)-[n:NAMES|REFERS_TO]->()
DELETE n
WITH DISTINCT p
SET p.mentions_checked_at = null, p.attribution_hash = null
"""

_CHAPTER_STAMP_CYPHER = """
MATCH (ch:Chapter {id: $chapter_id})-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (ch)-[m:MENTIONS]->()
DELETE m
WITH DISTINCT ch
UNWIND $character_ids AS character_id
MATCH (c:Chapter {id: character_id, category: 'Character'})
CREATE (ch)-[:MENTIONS {method: "rollup", confidence: 1.0}]->(c)
"""

_ATTRIBUTION_HASHES_CYPHER = """
MATCH (p:Paragraph)-[:PART_OF]->(:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
RETURN p.id AS id, p.attribution_hash AS hash
"""

_STAMP_ATTRIBUTION_HASHES_CYPHER = """
UNWIND $hashes AS row
MATCH (p:Paragraph {id: row.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
SET p.attribution_hash = row.hash
"""

_STAMP_CYPHER = """
MATCH (p:Paragraph {id: $paragraph_id})-[:PART_OF]->(ch:Chapter)-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (p)-[m:MENTIONS]->()
DELETE m
WITH DISTINCT p
SET p.mentions_checked_at = $checked_at
WITH p
UNWIND $verdicts AS verdict
MATCH (c:Chapter {id: verdict.character_id, category: 'Character'})
CREATE (p)-[:MENTIONS {method: verdict.method, confidence: verdict.confidence}]->(c)
"""

_STAMP_MANY_CYPHER = """
UNWIND $stamps AS stamp
MATCH (p:Paragraph {id: stamp.paragraph_id})-[:PART_OF]->(ch:Chapter)-[:PART_OF]->(d:Document {owner: $owner})
OPTIONAL MATCH (p)-[m:MENTIONS]->()
DELETE m
WITH DISTINCT p, stamp
SET p.mentions_checked_at = stamp.checked_at
WITH p, stamp
UNWIND stamp.verdicts AS verdict
MATCH (c:Chapter {id: verdict.character_id, category: 'Character'})
CREATE (p)-[:MENTIONS {method: verdict.method, confidence: verdict.confidence}]->(c)
"""


_STAMP_NAMES_CYPHER = """
UNWIND $stamps AS stamp
MATCH (p:Paragraph {id: stamp.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (p)<-[:PART_OF]-(:Sentence)<-[:PART_OF]-(:Token)-[n:NAMES]->()
DELETE n
WITH DISTINCT p, stamp
UNWIND stamp.names AS name
MATCH (p)<-[:PART_OF]-(:Sentence)<-[:PART_OF]-(t:Token {id: name.token_id})
MATCH (c:Chapter {id: name.character_id, category: 'Character'})-[:PART_OF]->(:Document {owner: $owner})
CREATE (t)-[:NAMES]->(c)
"""


_STAMP_REFERENCES_CYPHER = """
UNWIND $stamps AS stamp
MATCH (p:Paragraph {id: stamp.paragraph_id})-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
OPTIONAL MATCH (p)<-[:PART_OF]-(:Sentence)<-[:PART_OF]-(:Token)-[r:REFERS_TO]->()
DELETE r
WITH DISTINCT p, stamp
UNWIND stamp.references AS reference
MATCH (p)<-[:PART_OF]-(:Sentence)<-[:PART_OF]-(t:Token {id: reference.token_id})
MATCH (c:Chapter {id: reference.character_id, category: 'Character'})-[:PART_OF]->(:Document {owner: $owner})
CREATE (t)-[:REFERS_TO]->(c)
"""


# The text must still match, because a save can put a different word on the same token.
_TAG_PROPER_NOUNS_CYPHER = """
UNWIND $words AS word
MATCH (t:Token {id: word.token_id, text: word.text})
WHERE (t)-[:PART_OF]->(:Sentence)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {owner: $owner})
SET t.pos = 'PROPN'
"""


_TOKEN_NAMES_CYPHER = """
MATCH (ch:Chapter {id: $chapter_id})-[:PART_OF]->(:Document {owner: $owner})
MATCH (t:Token)-[:PART_OF]->(:Sentence)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(ch)
MATCH (t)-[:NAMES|REFERS_TO]->(c:Chapter)
RETURN t.id AS token_id, c.title AS title
"""


def _valid_mentions(states: list[dict[str, Any]]) -> dict[str, list[str]]:
    return {str(state["id"]): state["mentions"] for state in states if state["state"] == 3 and state["mentions"]}


class MentionsRepository:
    """Reads and writes the mention verdicts; not a model repository.

    The mentions have no model of their own — they are the cache between a
    paragraph and a character chapter — so this repository is plain Cypher
    over the session, shaped around the four states.
    """

    def __init__(self, session: SessionLike) -> None:
        self._session = session

    def paragraph_states(
        self,
        owner: str,
        *,
        chapter_id: str | None = None,
        document_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Every paragraph of the scope with its state number (1-4).

        Exactly one of *chapter_id* / *document_id* names the scope; a state-1
        paragraph is one with no stamp (its un-stamped MENTIONS, when present,
        are a tier-1 pass whose tier-2 judgement is still pending).
        """
        if chapter_id is not None:
            cypher = _CHAPTER_STATES_CYPHER
            params: dict[str, str | None] = {"chapter_id": chapter_id, "owner": owner}
        else:
            cypher = _DOCUMENT_STATES_CYPHER
            params = {"document_id": document_id, "owner": owner}
        records = list(self._session.run(cypher, params))
        states: list[dict[str, Any]] = []
        for record in records:
            checked = record.get("checked_at")
            mentions = record.get("mentions") or []
            if checked is None:
                state = 1
            elif not mentions:
                state = 2
            elif any(mention.get("stale") for mention in mentions):
                state = 4
            else:
                state = 3
            states.append(
                {
                    "id": str(record["id"]),
                    "state": state,
                    "index": record.get("index") or 0,
                    # the characters the valid verdicts name (empty for states 1/2/4)
                    "mentions": [str(m["character_id"]) for m in mentions if not m.get("stale")] if state == 3 else [],
                }
            )
        return states

    def paragraph_verdicts(self, owner: str, *, chapter_id: str) -> dict[str, list[dict[str, Any]]]:
        """Every paragraph's valid MENTIONS verdicts, keyed by paragraph id.

        The structured attribution pass merges the model's mentions into these verdicts
        without losing the method and confidence of the deterministic matches.
        """
        result: dict[str, list[dict[str, Any]]] = {}
        for record in self._session.run(_CHAPTER_VERDICTS_CYPHER, {"chapter_id": chapter_id, "owner": owner}):
            result[str(record["id"])] = [
                {
                    "character_id": str(mention["character_id"]),
                    "method": str(mention["method"]),
                    "confidence": float(mention["confidence"]),
                }
                for mention in record.get("mentions") or []
                if mention is not None and not mention.get("stale")
            ]
        return result

    def token_names(self, owner: str, *, chapter_id: str) -> dict[str, str]:
        """The character each of the chapter's names, and settled pronouns, means, as token id -> the character's title."""
        records = self._session.run(_TOKEN_NAMES_CYPHER, {"chapter_id": chapter_id, "owner": owner})
        return {str(record["token_id"]): str(record["title"]) for record in records}

    def tag_proper_nouns(self, words: list[dict[str, str]], *, owner: str) -> None:
        """Tag each `{token_id, text}` word as a proper noun, unless its text has changed."""
        self._session.run(_TAG_PROPER_NOUNS_CYPHER, {"words": words, "owner": owner})

    def document_mentions(self, document_id: str, owner: str) -> dict[str, list[str]]:
        """Return the document's paragraph id → mentioned character-chapter ids.

        Only paragraphs with a valid (state 3) verdict appear; a paragraph the
        verdicts say mentions nobody is simply absent from the map.
        """
        return _valid_mentions(self.paragraph_states(owner, document_id=document_id))

    def chapter_mentions(self, chapter_id: str, owner: str) -> dict[str, list[str]]:
        """Return what :meth:`document_mentions` does, for one chapter."""
        return _valid_mentions(self.paragraph_states(owner, chapter_id=chapter_id))

    def stamp(
        self,
        paragraph_id: str,
        verdicts: list[dict[str, Any]],
        *,
        owner: str,
        checked_at: str | None = None,
    ) -> None:
        """Replace *paragraph_id*'s verdicts wholesale and stamp it evaluated.

        *verdicts* is `[{character_id, method, confidence}]` — an empty list is
        a "mentions nobody" verdict, which is what turns the paragraph into
        state 2. Every write is scoped to *owner* the way every read is. A
        *checked_at* left off is a tier-1 partial write: verdicts become
        visible while the paragraph stays un-stamped for tier 2 to finish.
        """
        self._session.run(
            _STAMP_CYPHER,
            {
                "paragraph_id": paragraph_id,
                "verdicts": verdicts,
                "owner": owner,
                "checked_at": checked_at,
            },
        )

    def stamp_many(self, stamps: list[dict[str, Any]], *, owner: str) -> None:
        """Replace many paragraphs' verdicts and stamp them, in one query.

        *stamps* is `[{paragraph_id, verdicts, checked_at}]` — the same shape one
        :meth:`stamp` call takes, batched so a whole chapter's evaluation is one
        write instead of one per paragraph. An empty list writes nothing. A
        stamp that also carries `names` (`[{token_id, character_id}]`) replaces
        the NAMES links of its paragraph's tokens with those; a stamp without
        the key leaves them as they are. `references`, of the same shape, does so
        for the REFERS_TO links of the paragraph's pronouns.
        """
        if not stamps:
            return
        self._session.run(_STAMP_MANY_CYPHER, {"owner": owner, "stamps": stamps})
        named = [stamp for stamp in stamps if "names" in stamp]
        if named:
            self._session.run(_STAMP_NAMES_CYPHER, {"owner": owner, "stamps": named})
        referring = [stamp for stamp in stamps if "references" in stamp]
        if referring:
            self._session.run(_STAMP_REFERENCES_CYPHER, {"owner": owner, "stamps": referring})

    def attribution_hashes(self, chapter_id: str, *, owner: str) -> dict[str, str]:
        """Each paragraph's hash from the last structured attribution answer accepted for it."""
        records = self._session.run(_ATTRIBUTION_HASHES_CYPHER, {"chapter_id": chapter_id, "owner": owner})
        return {str(record["id"]): str(record["hash"]) for record in records if record["hash"] is not None}

    def stamp_attribution_hashes(self, hashes: dict[str, str], *, owner: str) -> None:
        """Record each paragraph's hash of the structured attribution answer just accepted for it."""
        if not hashes:
            return
        rows = [{"paragraph_id": paragraph_id, "hash": value} for paragraph_id, value in hashes.items()]
        self._session.run(_STAMP_ATTRIBUTION_HASHES_CYPHER, {"hashes": rows, "owner": owner})

    def reset(self, owner: str, *, chapter_id: str | None = None, document_id: str | None = None) -> None:
        """Forget every verdict in the scope: no stamp, no MENTIONS (all state 1).

        The sweep's ``--full`` uses it: a re-evaluation from nothing, the old
        verdicts not even kept as stale.
        """
        if chapter_id is not None:
            cypher = _CHAPTER_RESET_CYPHER
            params: dict[str, str | None] = {"chapter_id": chapter_id, "owner": owner}
        else:
            cypher = _DOCUMENT_RESET_CYPHER
            params = {"document_id": document_id, "owner": owner}
        self._session.run(cypher, params)

    def stamp_chapter(self, chapter_id: str, character_ids: list[str], *, owner: str) -> None:
        """Refresh the chapter's own MENTIONS rollup from its paragraphs' valid verdicts.

        The rollup is a view, never a judgement: the caller derives
        *character_ids* from the paragraph verdicts it just stamped, and this
        replaces the chapter's relationships wholesale.
        """
        self._session.run(
            _CHAPTER_STAMP_CYPHER,
            {"chapter_id": chapter_id, "character_ids": character_ids, "owner": owner},
        )

    def mark_stale(self, owner: str, *, chapter_id: str | None = None, document_id: str | None = None) -> None:
        """Invalidate every verdict in the scope (a chapter, or a whole document).

        Relationships become `stale: true` (state 4, kept until re-judged);
        paragraphs that had judged nobody (state 2) lose their stamp and return
        to state 1 — the name set changed, so their "no mentions" verdict is
        stale too, and only the evaluator can tell what the new names match.
        """
        if chapter_id is not None:
            cypher = _CHAPTER_MARK_STALE_CYPHER
            params: dict[str, str | None] = {"chapter_id": chapter_id, "owner": owner}
        else:
            cypher = _DOCUMENT_MARK_STALE_CYPHER
            params = {"document_id": document_id, "owner": owner}
        self._session.run(cypher, params)

    def mark_names_stale(self, document_id: str, *, names: list[dict[str, Any]], owner: str) -> None:
        """Send the manuscript paragraphs containing one of *names* back for evaluation.

        Each name is `{words, character_ids}`, its words in lower case. A
        paragraph containing it keeps its verdicts on every character not in
        `character_ids`.
        """
        self._session.run(
            _MARK_NAMES_STALE_CYPHER,
            {"document_id": document_id, "owner": owner, "names": names},
        )
