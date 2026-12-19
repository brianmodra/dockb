"""What the model said about each paragraph's point of view, kept so that it is not asked twice."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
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

IGNORED_POV_SENTENCES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ignored_pov_sentences (
    chapter_id  TEXT NOT NULL,
    sentence    TEXT NOT NULL,
    ignored_at  TEXT NOT NULL,
    PRIMARY KEY (chapter_id, sentence)
);
"""


@dataclass(frozen=True)
class PovProblem:
    """One break of the perspective, anchored to paragraph-relative character offsets.

    *suggestion* says how to fix it, and *examples* holds words that could replace those at fault, when the document
    asks for them and the model had something to add.
    *ignored* says that the writer chose to leave its sentence as it is. It is not part of a kept
    analysis, because the choice outlives the analysis.
    """

    start: int
    end: int
    problem: str
    explanation: str
    ignored: bool = False
    suggestion: str = ""
    examples: tuple[str, ...] = ()


@dataclass(frozen=True)
class PovAnalysis:
    """The problems found in a paragraph with exactly this *text*; an empty tuple means it was judged and has none."""

    text: str
    problems: tuple[PovProblem, ...]


def add_pov_analyses(connection: sqlite3.Connection) -> None:
    """Add the table of kept analyses to an existing database."""
    connection.executescript(POV_ANALYSES_SCHEMA_SQL)


def add_ignored_pov_sentences(connection: sqlite3.Connection) -> None:
    """Add the table of ignored sentences to an existing database."""
    connection.executescript(IGNORED_POV_SENTENCES_SCHEMA_SQL)


_KEPT_FIELDS = ("start", "end", "problem", "explanation", "suggestion", "examples")


def _problems_json(problems: tuple[PovProblem, ...]) -> str:
    return json.dumps([{field: getattr(problem, field) for field in _KEPT_FIELDS} for problem in problems])


def _problems_from_json(stored: str) -> tuple[PovProblem, ...]:
    """The problems in *stored*, where a row may lack a field of ``_KEPT_FIELDS`` or hold one that is no longer used."""
    return tuple(
        PovProblem(**{**{field: found[field] for field in _KEPT_FIELDS if field in found}, "examples": tuple(found.get("examples", ()))})
        for found in json.loads(stored)
    )


class PovAnalysisStoreMixin:
    """Accessors for the kept point-of-view analyses and the ignored sentences, for AccountStore.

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
            [(chapter_id, judged_by, analysis.text, _problems_json(analysis.problems), time, time) for analysis in analyses],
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
        return [PovAnalysis(row["text"], _problems_from_json(row["problems"])) for row in rows]

    def mark_pov_analyses_seen(self, chapter_id: str, judged_by: str, texts: list[str], seen_at: datetime) -> None:
        """Record that the analyses of *texts* were still in use at *seen_at*."""
        self._write_pov_rows(
            "UPDATE pov_analyses SET seen_at = ? WHERE chapter_id = ? AND judged_by = ? AND text = ?",
            [(seen_at.isoformat(), chapter_id, judged_by, text) for text in texts],
        )

    def delete_pov_analyses_unseen_since(self, cutoff: datetime) -> None:
        """Remove every analysis last seen before *cutoff*."""
        self._write_pov_rows("DELETE FROM pov_analyses WHERE seen_at < ?", [(cutoff.isoformat(),)])

    def set_pov_sentence_ignored(self, chapter_id: str, sentence: str, ignored: bool, changed_at: datetime) -> None:
        """Ignore the chapter's *sentence* from now on, or stop ignoring it."""
        if ignored:
            self._write_pov_rows(
                "INSERT OR IGNORE INTO ignored_pov_sentences (chapter_id, sentence, ignored_at) VALUES (?, ?, ?)",
                [(chapter_id, sentence, changed_at.isoformat())],
            )
        else:
            self._write_pov_rows("DELETE FROM ignored_pov_sentences WHERE chapter_id = ? AND sentence = ?", [(chapter_id, sentence)])

    def list_ignored_pov_sentences(self, chapter_id: str) -> set[str]:
        """The sentences the writer ignores in the chapter."""
        connection = self._connect()
        try:
            rows = connection.execute("SELECT sentence FROM ignored_pov_sentences WHERE chapter_id = ?", (chapter_id,)).fetchall()
        finally:
            connection.close()
        return {row["sentence"] for row in rows}

    def delete_pov_records(self, chapter_ids: list[str]) -> None:
        """Remove every analysis and ignored sentence of the chapters."""
        rows: list[tuple[str, ...]] = [(chapter_id,) for chapter_id in chapter_ids]
        self._write_pov_rows("DELETE FROM pov_analyses WHERE chapter_id = ?", rows)
        self._write_pov_rows("DELETE FROM ignored_pov_sentences WHERE chapter_id = ?", rows)

    def _write_pov_rows(self, statement: str, rows: list[tuple[str, ...]]) -> None:
        connection = self._connect()
        try:
            with connection:
                connection.executemany(statement, rows)
        finally:
            connection.close()
