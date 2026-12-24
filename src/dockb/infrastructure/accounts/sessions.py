"""One row per sign-in, so that a restart of the server signs nobody out."""

from __future__ import annotations

import sqlite3
from typing import Any

from .common import normalize_username, reject_unknown_user

SESSIONS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id_hash       TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);
"""


def add_sessions(connection: sqlite3.Connection) -> None:
    """Add the table of sign-ins."""
    connection.executescript(SESSIONS_SCHEMA_SQL)


class SessionStoreMixin:
    """Sign-in accessors for ``AccountStore``.

    Every time is a fixed-width ISO-8601 UTC string, because they are compared as text.
    """

    def _connect(self) -> sqlite3.Connection:
        raise NotImplementedError

    def add_session(self, username: str, *, id_hash: str, created_at: str, expires_at: str) -> None:
        """Record a sign-in to *username*'s account."""
        connection = self._connect()
        try:
            cursor = connection.execute(
                """
                INSERT INTO sessions (id_hash, user_id, created_at, last_seen_at, expires_at)
                SELECT ?, id, ?, ?, ? FROM users WHERE username = ?
                """,
                (id_hash, created_at, created_at, expires_at, normalize_username(username)),
            )
            reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def get_session(self, id_hash: str) -> dict[str, Any] | None:
        """Return a sign-in with its account's username and lifecycle state, or None."""
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT s.id_hash, s.created_at, s.expires_at,
                       u.username, u.blocked_at, u.deleted_at, u.credentials_changed_at
                  FROM sessions s JOIN users u ON u.id = s.user_id
                 WHERE s.id_hash = ?
                """,
                (id_hash,),
            ).fetchone()
        finally:
            connection.close()
        return dict(row) if row is not None else None

    def record_session_seen(self, id_hash: str, *, seen_at: str) -> None:
        """Record that a sign-in was still in use at *seen_at*."""
        connection = self._connect()
        try:
            connection.execute(
                "UPDATE sessions SET last_seen_at = ? WHERE id_hash = ?",
                (seen_at, id_hash),
            )
            connection.commit()
        finally:
            connection.close()

    def delete_session(self, id_hash: str) -> None:
        """End one sign-in. One that has already ended is not an error."""
        connection = self._connect()
        try:
            connection.execute(
                "DELETE FROM sessions WHERE id_hash = ?",
                (id_hash,),
            )
            connection.commit()
        finally:
            connection.close()

    def delete_ended_sessions(self, *, now: str, last_seen_by: str) -> None:
        """Delete the sign-ins that expired by *now* or were last seen at or before *last_seen_by*."""
        connection = self._connect()
        try:
            connection.execute(
                "DELETE FROM sessions WHERE expires_at <= ? OR last_seen_at <= ?",
                (now, last_seen_by),
            )
            connection.commit()
        finally:
            connection.close()
