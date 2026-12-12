"""The model work waiting for an account's after hours, stored so a restart keeps it."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

CHAPTER_ATTRIBUTION = "chapter_attribution"
DOCUMENT_JUDGE = "document_judge"

PENDING_WORK_SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS pending_model_work (
    key          TEXT PRIMARY KEY,
    kind         TEXT NOT NULL CHECK (kind IN ('{CHAPTER_ATTRIBUTION}', '{DOCUMENT_JUDGE}')),
    owner        TEXT NOT NULL,
    document_id  TEXT,
    saved_at     TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class PendingWork:
    """One waiting job: what to rebuild, for which account, and when its chapter was last saved.

    *key* is the chapter the job belongs to: the saved manuscript chapter for
    ``CHAPTER_ATTRIBUTION``, or the changed character chapter for
    ``DOCUMENT_JUDGE``, whose *document_id* names the document to judge.
    """

    key: str
    kind: str
    owner: str
    saved_at: datetime
    document_id: str | None = None


def add_pending_model_work(connection: sqlite3.Connection) -> None:
    """Add the waiting-work table to an existing database."""
    connection.executescript(PENDING_WORK_SCHEMA_SQL)


class PendingWorkStoreMixin:
    """Accessors for the waiting model work, for AccountStore."""

    def _connect(self) -> sqlite3.Connection:
        raise NotImplementedError

    def put_pending_work(self, work: PendingWork) -> None:
        """Store *work*, replacing any row with the same key."""
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO pending_model_work (key, kind, owner, document_id, saved_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (key) DO UPDATE SET
                    kind = excluded.kind,
                    owner = excluded.owner,
                    document_id = excluded.document_id,
                    saved_at = excluded.saved_at
                """,
                (work.key, work.kind, work.owner, work.document_id, work.saved_at.isoformat()),
            )
            connection.commit()
        finally:
            connection.close()

    def delete_pending_work(self, key: str) -> None:
        """Remove the row for *key*; a missing row is ignored."""
        connection = self._connect()
        try:
            connection.execute("DELETE FROM pending_model_work WHERE key = ?", (key,))
            connection.commit()
        finally:
            connection.close()

    def list_pending_work(self) -> list[PendingWork]:
        """Every stored row, oldest save first."""
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT key, kind, owner, document_id, saved_at FROM pending_model_work ORDER BY saved_at, key"
            ).fetchall()
        finally:
            connection.close()
        return [
            PendingWork(
                key=row["key"],
                kind=row["kind"],
                owner=row["owner"],
                saved_at=datetime.fromisoformat(row["saved_at"]),
                document_id=row["document_id"],
            )
            for row in rows
        ]
