"""What the model said about each paragraph's point of view, kept so that it is not asked twice."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime

POV_ANALYSES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS pov_analyses (
    chapter_id   TEXT NOT NULL,
    judged_by    TEXT NOT NULL,
    text         TEXT NOT NULL,
    problems     TEXT NOT NULL,
    analysed_at  TEXT NOT NULL,
    seen_at      TEXT NOT NULL,
    PRIMARY KEY (chapter_id, judged_by, text)
);
"""


@dataclass(frozen=True)
class PovProblem:
    """One break of the perspective, anchored to paragraph-relative character offsets."""

    start: int
    end: int
    problem: str
    explanation: str


@dataclass(frozen=True)
class PovAnalysis:
    """The problems found in a paragraph with exactly this *text*; an empty tuple means it was judged and has none."""

    text: str
    problems: tuple[PovProblem, ...]


def add_pov_analyses(connection: sqlite3.Connection) -> None:
    """Add the table of kept analyses to an existing database."""
    connection.executescript(POV_ANALYSES_SCHEMA_SQL)


class PovAnalysisStoreMixin:
    """Accessors for the kept point-of-view analyses, for AccountStore.

    *judged_by* names the rules an analysis was made under. Times are aware UTC datetimes.
    """

    def _connect(self) -> sqlite3.Connection:
        raise NotImplementedError

    def put_pov_analyses(self, chapter_id: str, judged_by: str, analyses: list[PovAnalysis], analysed_at: datetime) -> None:
        """Keep *analyses*, each replacing the one of the same text."""
        time = analysed_at.isoformat()
        self._write_pov_rows(
            """
            INSERT INTO pov_analyses (chapter_id, judged_by, text, problems, analysed_at, seen_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (chapter_id, judged_by, text) DO UPDATE SET
                problems = excluded.problems,
                analysed_at = excluded.analysed_at,
                seen_at = excluded.seen_at
            """,
            [
                (chapter_id, judged_by, analysis.text, json.dumps([asdict(found) for found in analysis.problems]), time, time)
                for analysis in analyses
            ],
        )

    def list_pov_analyses(self, chapter_id: str, judged_by: str) -> list[PovAnalysis]:
        """The chapter's analyses made under *judged_by*, newest first."""
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT text, problems FROM pov_analyses WHERE chapter_id = ? AND judged_by = ? ORDER BY analysed_at DESC, rowid DESC",
                (chapter_id, judged_by),
            ).fetchall()
        finally:
            connection.close()
        return [PovAnalysis(row["text"], tuple(PovProblem(**found) for found in json.loads(row["problems"]))) for row in rows]

    def mark_pov_analyses_seen(self, chapter_id: str, judged_by: str, texts: list[str], seen_at: datetime) -> None:
        """Record that the analyses of *texts* were still in use at *seen_at*."""
        self._write_pov_rows(
            "UPDATE pov_analyses SET seen_at = ? WHERE chapter_id = ? AND judged_by = ? AND text = ?",
            [(seen_at.isoformat(), chapter_id, judged_by, text) for text in texts],
        )

    def delete_pov_analyses_unseen_since(self, cutoff: datetime) -> None:
        """Remove every analysis last seen before *cutoff*."""
        self._write_pov_rows("DELETE FROM pov_analyses WHERE seen_at < ?", [(cutoff.isoformat(),)])

    def delete_pov_analyses(self, chapter_ids: list[str]) -> None:
        """Remove every analysis of the chapters."""
        self._write_pov_rows("DELETE FROM pov_analyses WHERE chapter_id = ?", [(chapter_id,) for chapter_id in chapter_ids])

    def _write_pov_rows(self, statement: str, rows: list[tuple[str, ...]]) -> None:
        connection = self._connect()
        try:
            with connection:
                connection.executemany(statement, rows)
        finally:
            connection.close()
