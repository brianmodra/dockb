"""Repository for the scores of how lines are spoken, which `services/README_voice.md` specifies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from dockb.infrastructure.neo4j.session_like import SessionLike

_SCORES_CYPHER = """
MATCH (u:Utterance)-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE u.voice_scored_with = $scored_with
RETURN u.id AS id, u.voice_scores AS scores
"""

_STORE_SCORES_CYPHER = """
UNWIND $rows AS row
MATCH (u:Utterance {id: row.id})-[:PART_OF]->(:Paragraph)-[:PART_OF]->(:Chapter)-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
SET u.voice_scores = row.scores, u.voice_scored_with = $scored_with
RETURN count(DISTINCT u) AS stored
"""

_MARK_ANALYSED_CYPHER = """
MATCH (c:Chapter {category: 'Character'})-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE c.id IN $character_ids
SET c.voice_analysed_at = $analysed_at
"""

_ANALYSED_AT_CYPHER = """
MATCH (c:Chapter {category: 'Character'})-[:PART_OF]->(:Document {id: $document_id, owner: $owner})
WHERE c.voice_analysed_at IS NOT NULL
RETURN c.id AS id, c.voice_analysed_at AS analysed_at
"""


class VoiceRepository:
    """Reads and writes the voice scores of utterances, and when each character was last analysed."""

    def __init__(self, session: SessionLike) -> None:
        self._session = session

    def scores(self, document_id: str, *, owner: str, scored_with: str) -> dict[str, tuple[int, ...]]:
        """Each utterance of *owner*'s document that has scores given by *scored_with*, mapped to them."""
        params = {"document_id": document_id, "owner": owner, "scored_with": scored_with}
        return {str(row["id"]): tuple(row["scores"]) for row in self._session.run(_SCORES_CYPHER, params)}

    def store_scores(self, document_id: str, scores: Mapping[str, Sequence[int]], *, owner: str, scored_with: str) -> int:
        """Store the *scores* of each utterance that still exists in *owner*'s document, and count the stored."""
        rows = [{"id": utterance_id, "scores": list(values)} for utterance_id, values in scores.items()]
        params = {"document_id": document_id, "owner": owner, "scored_with": scored_with, "rows": rows}
        return int(list(self._session.run(_STORE_SCORES_CYPHER, params))[0]["stored"])

    def mark_analysed(self, document_id: str, character_ids: Sequence[str], *, owner: str, analysed_at: datetime) -> None:
        """Record that these characters of *owner*'s document were analysed at *analysed_at*, which has a time zone."""
        params = {
            "document_id": document_id,
            "owner": owner,
            "character_ids": list(character_ids),
            "analysed_at": analysed_at.isoformat(),
        }
        self._session.run(_MARK_ANALYSED_CYPHER, params)

    def analysed_at(self, document_id: str, *, owner: str) -> dict[str, datetime]:
        """When each character of *owner*'s document that was ever analysed last was."""
        rows = self._session.run(_ANALYSED_AT_CYPHER, {"document_id": document_id, "owner": owner})
        return {str(row["id"]): datetime.fromisoformat(row["analysed_at"]) for row in rows}
