"""Server-owned account data, tokens, and per-user app state in SQLite.

The relational store lives as a single ``dockb_app.db`` file beside the
backend's owned markdown tree (``DOCKB_CHAPTERS_DIR``). Accounts are not
part of the document graph (Neo4j), so they live in their own SQLite store.

User identity is the unique ``users.username`` column everywhere: sessions,
cookies, and app state all carry it — the account's own for a password sign-in,
the OAuth profile username otherwise.

See ``README_auth.md``.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from .common import (
    AccountError,
    EmailTakenError,
    TokenEncryptor,
    UnknownUserError,
    UsernameTakenError,
    normalize_username,
)
from .common import (
    constraint_error as _constraint_error,
)
from .common import (
    now_iso as _now,
)
from .common import (
    reject_unknown_user as _reject_unknown_user,
)
from .credits import (
    CREDITS_SCHEMA_SQL,
    WELCOME_CREDITS_SCHEMA_SQL,
    CreditStoreMixin,
    add_credit_tables,
    add_welcome_credit_addresses,
)
from .exports import EXPORTS_SCHEMA_SQL, ExportStoreMixin, add_exports, share_line_spacing
from .model_usage import MODEL_USAGE_SCHEMA_SQL, ModelUsageStoreMixin, add_model_usage_table
from .pending_work import PENDING_WORK_SCHEMA_SQL, PendingWorkStoreMixin, accept_every_kind_of_work, add_pending_model_work
from .pov_analyses import (
    IGNORED_POV_SENTENCES_SCHEMA_SQL,
    POV_ANALYSES_SCHEMA_SQL,
    PovAnalysisStoreMixin,
    add_ignored_pov_sentences,
    add_pov_analyses,
)
from .sessions import SESSIONS_SCHEMA_SQL, SessionStoreMixin, add_sessions
from .two_factor import (
    TWO_FACTOR_KEY_CONTEXT,
    TWO_FACTOR_SCHEMA_SQL,
    TwoFactorStoreMixin,
    add_last_totp_step,
    add_two_factor,
)

__all__ = [
    "AccountError",
    "AccountStore",
    "EmailTakenError",
    "TokenEncryptor",
    "UnknownUserError",
    "UsernameTakenError",
]

_DB_FILENAME = "dockb_app.db"
# How long a connection waits for another writer before it fails with "database is locked".
_BUSY_TIMEOUT_SECONDS = 5.0

logger = logging.getLogger(__name__)


class AccountStore(  # pylint: disable=too-many-public-methods
    SessionStoreMixin,
    TwoFactorStoreMixin,
    PendingWorkStoreMixin,
    PovAnalysisStoreMixin,
    ExportStoreMixin,
    ModelUsageStoreMixin,
    CreditStoreMixin,
):
    """SQLite store for users, oauth accounts, and per-user app state.

    Identities are usernames. ``users`` keeps an internal numeric-style UUID
    id only for the ``oauth_accounts`` foreign key; every public accessor and
    the ``app_state`` table are keyed by ``users.username``.
    """

    def __init__(self, base_dir: Path, secret: str) -> None:
        self._db_path = Path(base_dir) / _DB_FILENAME
        self._preparation_lock = threading.Lock()
        self._database_prepared = False
        self._encryptor = TokenEncryptor(secret)
        self._totp_encryptor = TokenEncryptor(f"{TWO_FACTOR_KEY_CONTEXT}:{secret}")

    # ------------------------------------------------------------------ wiring

    def _connect(self) -> sqlite3.Connection:
        """Open a connection, having first brought the database up to the current version."""
        self._prepare_database_once()
        return self._open()

    def _open(self) -> sqlite3.Connection:
        """Open a connection to the database as it stands."""
        connection = sqlite3.connect(self._db_path, timeout=_BUSY_TIMEOUT_SECONDS)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _prepare_database_once(self) -> None:
        """Create or migrate the database on this store's first connection.

        The flag is set only after every step succeeds, so a preparation that fails is
        tried again by the next connection rather than leaving an old schema in use.
        """
        with self._preparation_lock:
            if self._database_prepared:
                return
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            connection = self._open()
            try:
                connection.execute("PRAGMA journal_mode = WAL")
                self._bring_schema_up_to_date(connection)
            finally:
                connection.close()
            self._database_prepared = True

    def _bring_schema_up_to_date(self, connection: sqlite3.Connection) -> None:
        """Create a new database in its current shape, or migrate an existing one.

        A database created here already has the full current shape, so it is stamped
        at the current version rather than migrated. An existing database is stepped
        through the migrations below, because ``_SCHEMA`` alone is made entirely of
        ``CREATE TABLE IF NOT EXISTS`` and would silently leave new columns absent.
        """
        pre_existing = self._table_exists(connection, "users")
        connection.executescript(_SCHEMA)
        if pre_existing:
            self._apply_migrations(connection)
        else:
            # Nothing to reconcile on a database that did not exist, so the unique
            # email index can be created straight away. An existing one goes through
            # the migration below, which has to resolve duplicates before the index
            # can hold.
            connection.executescript(_EMAIL_UNIQUE_INDEX)
            connection.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        connection.commit()

    @staticmethod
    def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
        """Return whether a table named *name* is present."""
        row = connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone()
        return row is not None

    def _apply_migrations(self, connection: sqlite3.Connection) -> None:
        """Step an existing database up to ``_SCHEMA_VERSION``.

        ``PRAGMA user_version`` is an integer held in the file header, so it records
        how far this database has been taken without a second bookkeeping table. Each
        step stamps its version only after it succeeds; see ``_add_password_credentials``
        for why that ordering matters.
        """
        current = connection.execute("PRAGMA user_version").fetchone()[0]
        for version, apply_step in _MIGRATIONS:
            if version <= current:
                continue
            apply_step(connection)
            connection.execute(f"PRAGMA user_version = {version}")

    # ------------------------------------------------------------------ users

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        """Return the user row with internal id *user_id*, or None."""
        connection = self._connect()
        try:
            row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        finally:
            connection.close()
        return dict(row) if row is not None else None

    def get_user(self, username: str) -> dict[str, Any] | None:
        """Return the user row with *username*, or None."""
        connection = self._connect()
        try:
            row = connection.execute("SELECT * FROM users WHERE username = ?", (normalize_username(username),)).fetchone()
        finally:
            connection.close()
        return dict(row) if row is not None else None

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        """Return the user row with *email*, or None."""
        connection = self._connect()
        try:
            row = connection.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
        finally:
            connection.close()
        return dict(row) if row is not None else None

    def get_user_by_provider_account(self, provider: str, provider_account_id: str) -> dict[str, Any] | None:
        """Return the user linked to a provider account, or None."""
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT u.* FROM users u
                JOIN oauth_accounts oa ON oa.user_id = u.id
                WHERE oa.provider = ? AND oa.provider_account_id = ?
                """,
                (provider, provider_account_id),
            ).fetchone()
        finally:
            connection.close()
        return dict(row) if row is not None else None

    def upsert_provider_user(  # pylint: disable=too-many-arguments
        # token/expires_at are keyword-only and keep the login call site readable
        self,
        provider: str,
        provider_account_id: str,
        *,
        username: str,
        email: str | None,
        display_name: str,
        avatar_url: str | None,
        token: str | None = None,
        expires_at: str | None = None,
    ) -> str:
        """Return the username for a provider account, creating or refreshing the profile.

        First login creates a ``users`` row and links it to the provider account;
        later logins refresh profile fields (username included) and the encrypted
        token in place, with no account merging across providers.

        An address already held by a *different* account is refused before anything is
        written, so a failed login leaves neither a ``users`` row nor a provider link.
        """
        key = normalize_username(username)
        user = self.get_user_by_provider_account(provider, provider_account_id)
        ciphertext = self._encryptor.encrypt(token) if token is not None else None
        connection = self._connect()
        try:
            user_id = self._write_provider_profile(
                connection,
                username=key,
                email=email or None,
                display_name=display_name,
                avatar_url=avatar_url,
                user=user,
            )
            connection.execute(
                """
                INSERT INTO oauth_accounts (provider, provider_account_id, user_id, token, expires_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (provider, provider_account_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    token = excluded.token,
                    expires_at = excluded.expires_at
                """,
                (provider, provider_account_id, user_id, ciphertext, expires_at),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            raise _constraint_error(exc) from exc
        finally:
            connection.close()
        return key

    def _write_provider_profile(  # pylint: disable=too-many-arguments
        # the profile fields are the users columns, kept together so the insert and the
        # update below read as the two halves of one upsert
        self,
        connection: sqlite3.Connection,
        *,
        username: str,
        email: str | None,
        display_name: str,
        avatar_url: str | None,
        user: dict[str, Any] | None,
    ) -> str:
        """Create or refresh the ``users`` row behind a provider login, returning its id.

        *user* is the row already linked to this provider account, or None on a first
        login. An address held by a different account is refused here, before the
        statement runs, so a failed login leaves neither a ``users`` row nor a link.
        """
        if user is None:
            self._require_email_free(connection, email, user_id=None)
            user_id = str(uuid.uuid4())
            connection.execute(
                "INSERT INTO users (id, username, email, display_name, avatar_url) VALUES (?, ?, ?, ?, ?)",
                (user_id, username, email, display_name, avatar_url),
            )
            return user_id
        existing_id: str = user["id"]
        self._require_email_free(connection, email, user_id=existing_id)
        connection.execute(
            "UPDATE users SET username = ?, email = ?, display_name = ?, avatar_url = ? WHERE id = ?",
            (username, email, display_name, avatar_url, existing_id),
        )
        return existing_id

    @staticmethod
    def _require_email_free(connection: sqlite3.Connection, email: str | None, *, user_id: str | None) -> None:
        """Raise EmailTakenError when *email* belongs to an account other than *user_id*.

        Checked rather than left to the constraint so the refusal happens before the
        surrounding statement runs. A NULL address is free, since NULL does not collide.
        """
        if email is None:
            return
        if user_id is None:
            taken = connection.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
        else:
            taken = connection.execute("SELECT 1 FROM users WHERE email = ? AND id != ?", (email, user_id)).fetchone()
        if taken is not None:
            raise EmailTakenError("that email address is already in use")

    # ------------------------------------------------- credentials and state

    def create_user(  # pylint: disable=too-many-arguments
        # the keyword-only arguments are the users columns a caller may set, and keeping
        # them named is what lets the admin CLI read as a sentence
        self,
        username: str,
        *,
        email: str | None,
        display_name: str,
        avatar_url: str | None = None,
        password_hash: str | None = None,
        must_change_password: bool = False,
    ) -> str:
        """Insert a new user row and return its normalized username.

        Raises UsernameTakenError or EmailTakenError rather than an IntegrityError, so
        the CLI can say which of the two collided. *email* of None is stored as NULL
        and not '', because a unique constraint does not collide two NULLs.
        """
        key = normalize_username(username)
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO users (
                    id, username, email, display_name, avatar_url,
                    password_hash, must_change_password
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    key,
                    email or None,
                    display_name,
                    avatar_url,
                    password_hash,
                    int(must_change_password),
                ),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            raise _constraint_error(exc) from exc
        finally:
            connection.close()
        return key

    def get_credentials(self, username: str) -> dict[str, Any] | None:
        """Return the account's sign-in state for *username*, or None when absent.

        The row a login needs: the password hash (None means this account cannot sign
        in with a password), must_change_password, blocked_at, deleted_at, and
        credentials_changed_at. Never returns the OAuth token.
        """
        connection = self._connect()
        try:
            row = connection.execute(
                """
                SELECT username, password_hash, must_change_password, blocked_at,
                       deleted_at, credentials_changed_at
                FROM users WHERE username = ?
                """,
                (normalize_username(username),),
            ).fetchone()
        finally:
            connection.close()
        return dict(row) if row is not None else None

    def set_password_hash(
        self,
        username: str,
        password_hash: str | None,
        *,
        must_change_password: bool = False,
    ) -> None:
        """Store *password_hash* on *username* and stamp ``credentials_changed_at``.

        The stamp ends every session that began before it.
        """
        stamp = _now()
        connection = self._connect()
        try:
            cursor = connection.execute(
                "UPDATE users SET password_hash = ?, must_change_password = ?, credentials_changed_at = ? WHERE username = ?",
                (password_hash, int(must_change_password), stamp, normalize_username(username)),
            )
            _reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def record_login(self, username: str) -> None:
        """Stamp ``last_login_at`` on *username* after a successful sign-in.

        Distinct from ``credentials_changed_at``, which is about invalidating sessions
        rather than recording that someone arrived.
        """
        connection = self._connect()
        try:
            cursor = connection.execute(
                "UPDATE users SET last_login_at = ? WHERE username = ?",
                (_now(), normalize_username(username)),
            )
            _reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def block_user(self, username: str) -> None:
        """Refuse logins for *username* and stamp ``credentials_changed_at``."""
        stamp = _now()
        connection = self._connect()
        try:
            cursor = connection.execute(
                "UPDATE users SET blocked_at = ?, credentials_changed_at = ? WHERE username = ?",
                (stamp, stamp, normalize_username(username)),
            )
            _reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def unblock_user(self, username: str) -> None:
        """Clear ``blocked_at`` for *username*, leaving ``credentials_changed_at``.

        Unblocking is not a credential change and must not invalidate anything: there are
        no live sessions to invalidate, since blocking already removed them.
        """
        connection = self._connect()
        try:
            cursor = connection.execute(
                "UPDATE users SET blocked_at = NULL WHERE username = ?",
                (normalize_username(username),),
            )
            _reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def soft_delete_user(self, username: str) -> None:
        """Stamp ``deleted_at`` for *username* and stamp ``credentials_changed_at``.

        Soft, so the row, its app state and its OAuth links survive and the manuscripts
        it wrote stay attributable. The username therefore stays taken.
        """
        stamp = _now()
        connection = self._connect()
        try:
            cursor = connection.execute(
                "UPDATE users SET deleted_at = ?, credentials_changed_at = ? WHERE username = ?",
                (stamp, stamp, normalize_username(username)),
            )
            _reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def restore_user(self, username: str) -> None:
        """Clear ``deleted_at`` for *username* and stamp ``credentials_changed_at``.

        The inverse of ``soft_delete_user``, and deliberately narrow: it touches nothing
        else, so it restores the credentials that survived the delete rather than
        re-arming ``must_change_password`` or re-issuing a password.

        It does stamp the credentials, because a session that began before the delete
        must not come back to life with the account. Otherwise delete followed by
        undelete would reinstate a session issued while the account was meant to be
        gone.
        """
        stamp = _now()
        connection = self._connect()
        try:
            cursor = connection.execute(
                "UPDATE users SET deleted_at = NULL, credentials_changed_at = ? WHERE username = ?",
                (stamp, normalize_username(username)),
            )
            _reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def set_admin(self, username: str, is_admin: bool) -> None:
        """Give *username* the admin role, or take it away.

        ``credentials_changed_at`` is not stamped, because the role is read on every request and so changes
        for a live session without ending it.
        """
        connection = self._connect()
        try:
            cursor = connection.execute("UPDATE users SET is_admin = ? WHERE username = ?", (int(is_admin), normalize_username(username)))
            _reject_unknown_user(cursor.rowcount, username)
            connection.commit()
        finally:
            connection.close()

    def list_users(self) -> list[dict[str, Any]]:
        """Return every account, oldest first, without password hashes.

        Excludes the hash: this feeds the CLI's ``users list``, and a listing
        has no use for it. The id is included — the MCP mint route names the
        account by it.
        """
        connection = self._connect()
        try:
            rows = connection.execute("""
                SELECT id, username, email, display_name, avatar_url, must_change_password,
                       two_factor_method, is_admin, blocked_at, deleted_at, last_login_at, created_at
                FROM users ORDER BY created_at, username
                """).fetchall()
        finally:
            connection.close()
        return [dict(row) for row in rows]

    # ----------------------------------------------------------- oauth links

    def link_provider_account(  # pylint: disable=too-many-arguments
        # token/expiry are keyword-only and keep the call sites readable
        self,
        username: str,
        provider: str,
        provider_account_id: str,
        *,
        token: str | None = None,
        expires_at: str | None = None,
    ) -> None:
        """Record *provider_account_id* on *username*, storing the token encrypted."""
        user = self.get_user(username)
        if user is None:
            raise ValueError(f"unknown user '{username}'")
        ciphertext = self._encryptor.encrypt(token) if token is not None else None
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO oauth_accounts (provider, provider_account_id, user_id, token, expires_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (provider, provider_account_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    token = excluded.token,
                    expires_at = excluded.expires_at
                """,
                (provider, provider_account_id, user["id"], ciphertext, expires_at),
            )
            connection.commit()
        finally:
            connection.close()

    def get_provider_account(self, provider: str, provider_account_id: str) -> dict[str, Any] | None:
        """Return the provider account with its token decrypted, or None."""
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT * FROM oauth_accounts WHERE provider = ? AND provider_account_id = ?",
                (provider, provider_account_id),
            ).fetchone()
        finally:
            connection.close()
        if row is None:
            return None
        attrs = dict(row)
        token_ciphertext = attrs.pop("token", None)
        attrs["token"] = self._encryptor.decrypt(token_ciphertext) if isinstance(token_ciphertext, bytes) else None
        return attrs

    # ------------------------------------------------------------- app state

    def get_app_state(self, username: str) -> dict[str, Any] | None:
        """Return the username's app-state row, or None."""
        connection = self._connect()
        try:
            row = connection.execute("SELECT * FROM app_state WHERE username = ?", (username,)).fetchone()
        finally:
            connection.close()
        return dict(row) if row is not None else None

    def get_proofreading_language(self, username: str) -> str | None:
        """Return the proofreading language *username* last chose, if any."""
        connection = self._connect()
        try:
            row = connection.execute(
                "SELECT proofreading_language FROM app_state WHERE username = ?",
                (username,),
            ).fetchone()
        finally:
            connection.close()
        return None if row is None else cast("str | None", row["proofreading_language"])

    def set_proofreading_language(self, username: str, language: str) -> None:
        """Store *username*'s proofreading language without touching their other state."""
        connection = self._connect()
        try:
            connection.execute(
                """
                INSERT INTO app_state (username, proofreading_language, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT (username) DO UPDATE SET
                    proofreading_language = excluded.proofreading_language,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (username, language),
            )
            connection.commit()
        finally:
            connection.close()

    def set_app_state(self, username: str, state: dict[str, Any]) -> None:
        """Write the app-state fields *state* carries, inserting the row when absent.

        A field *state* leaves out keeps its stored value, because the editor saves one
        field at a time; a field set to None is cleared. The keys become column names,
        so a key outside ``APP_STATE_FIELDS`` is refused rather than written.
        """
        unknown = sorted(set(state) - set(APP_STATE_FIELDS))
        if unknown:
            raise ValueError(f"app state has no field(s): {', '.join(unknown)}")
        columns = [field for field in APP_STATE_FIELDS if field in state]
        column_list = "".join(f", {column}" for column in columns)
        placeholders = "".join(", ?" for _ in columns)
        updates = "".join(f"{column} = excluded.{column}, " for column in columns)
        connection = self._connect()
        try:
            # The column names come from APP_STATE_FIELDS and every caller's value is bound, so no input reaches the SQL text.
            connection.execute(
                f"""
                INSERT INTO app_state (username{column_list}, updated_at)
                VALUES (?{placeholders}, CURRENT_TIMESTAMP)
                ON CONFLICT (username) DO UPDATE SET {updates}updated_at = CURRENT_TIMESTAMP
                """,  # nosec B608
                (username, *(state[column] for column in columns)),
            )
            connection.commit()
        finally:
            connection.close()

    # --------------------------------------------------------------- glossary

    def get_glossary(self, username: str, document_id: str) -> list[str]:
        """Return the accepted words stored for *document_id* under *username*."""
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                SELECT word FROM document_glossary
                 WHERE username = ? AND document_id = ?
                 ORDER BY word COLLATE NOCASE, word
                """,
                (normalize_username(username), document_id),
            ).fetchall()
        finally:
            connection.close()
        return [str(row["word"]) for row in rows]

    def set_glossary(self, username: str, document_id: str, words: list[str]) -> None:
        """Replace the accepted words stored for *document_id* under *username*."""
        username = normalize_username(username)
        connection = self._connect()
        try:
            with connection:
                connection.execute(
                    "DELETE FROM document_glossary WHERE username = ? AND document_id = ?",
                    (username, document_id),
                )
                connection.executemany(
                    "INSERT INTO document_glossary (username, document_id, word) VALUES (?, ?, ?)",
                    [(username, document_id, word) for word in words],
                )
        finally:
            connection.close()


_SCHEMA_VERSION = 26

# The app-state columns the editor writes through ``set_app_state``.
APP_STATE_FIELDS = (
    "last_document_id",
    "panel_widths",
    "edit_mode",
    "chapter_list_fields",
    "raw_markdown_enabled",
    "after_hours_start",
    "time_zone",
    "editor_font",
    "editor_font_size",
    "dialogue_quotes",
)

# Created by name rather than as an inline UNIQUE on the column, so a fresh database and
# a migrated one hold it under the same name. SQLite cannot add a constraint with ALTER
# TABLE, which is why this is a statement rather than part of the users column list, and
# why it cannot live in _SCHEMA either: _SCHEMA runs before the migration below, and this
# constraint would then be attempted before the duplicate addresses it refuses are gone.
_EMAIL_UNIQUE_INDEX = "CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique ON users (email);"

# An existing database predates every column below and predates the unique email
# index, and it may already hold the duplicates that index refuses: a password account
# wrote an empty string rather than NULL, and a provider may have reported the same
# address twice. The duplicates are resolved first or creating the index fails and the
# backend will not start. The earliest row keeps the address and the rest are nulled,
# which loses an unverified address the CLI can re-supply.
_PASSWORD_CREDENTIALS_MIGRATION = """
UPDATE users SET email = NULL WHERE email IS NOT NULL AND TRIM(email) = '';

UPDATE users SET email = NULL
 WHERE email IS NOT NULL
   AND EXISTS (
       SELECT 1 FROM users AS earlier
        WHERE earlier.email = users.email AND earlier.rowid < users.rowid
   );

ALTER TABLE users ADD COLUMN password_hash TEXT;
ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN blocked_at TEXT;
ALTER TABLE users ADD COLUMN last_login_at TEXT;
ALTER TABLE users ADD COLUMN credentials_changed_at TEXT;
ALTER TABLE users ADD COLUMN deleted_at TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique ON users (email);
"""


def _warn_about_discarded_emails(connection: sqlite3.Connection) -> None:
    """Log every account whose address the migration below is about to clear.

    Both of the migration's ``UPDATE`` statements silently delete an unverified address,
    and an operator has no other way to learn which ones were lost, so each affected
    account is named. The address itself is not logged: the username is what an operator
    needs in order to re-supply it through the CLI.
    """
    rows = connection.execute("""
        SELECT username FROM users
         WHERE email IS NOT NULL
           AND (
               TRIM(email) = ''
               OR EXISTS (
                   SELECT 1 FROM users AS earlier
                    WHERE earlier.email = users.email AND earlier.rowid < users.rowid
               )
           )
         ORDER BY username
        """).fetchall()
    for row in rows:
        logger.warning(
            "cleared the stored email address of user %r to make email unique, because it was "
            "blank or already held by an earlier user; re-supply it with the users CLI if it is wanted",
            row["username"],
        )


_DOCUMENT_GLOSSARY_MIGRATION = """
CREATE TABLE IF NOT EXISTS document_glossary (
    username     TEXT NOT NULL,
    document_id  TEXT NOT NULL,
    word         TEXT NOT NULL,
    PRIMARY KEY (username, document_id, word),
    FOREIGN KEY (username) REFERENCES users (username) ON DELETE CASCADE
);
"""


def _add_document_glossary(connection: sqlite3.Connection) -> None:
    """Add the per-document proofreading glossary table."""
    connection.executescript(_DOCUMENT_GLOSSARY_MIGRATION)


_PROOFREADING_LANGUAGE_MIGRATION = "ALTER TABLE app_state ADD COLUMN proofreading_language TEXT;"


def _add_proofreading_language(connection: sqlite3.Connection) -> None:
    """Add the per-user proofreading language preference to app state.

    ``_SCHEMA`` runs first and creates ``app_state`` with the column already in
    place when the table was missing entirely, so the ``ALTER`` is skipped there
    rather than failing on a duplicate column.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_state)")}
    if "proofreading_language" not in columns:
        connection.executescript(_PROOFREADING_LANGUAGE_MIGRATION)


_CHAPTER_LIST_FIELDS_MIGRATION = "ALTER TABLE app_state ADD COLUMN chapter_list_fields TEXT;"


def _add_chapter_list_fields(connection: sqlite3.Connection) -> None:
    """Add the chapter list's displayed fields to app state.

    ``_SCHEMA`` creates ``app_state`` with the column already in place when the
    table was missing entirely, so the ``ALTER`` is skipped there.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_state)")}
    if "chapter_list_fields" not in columns:
        connection.executescript(_CHAPTER_LIST_FIELDS_MIGRATION)


_RAW_MARKDOWN_ENABLED_MIGRATION = "ALTER TABLE app_state ADD COLUMN raw_markdown_enabled TEXT;"


def _add_after_hours(connection: sqlite3.Connection) -> None:
    """Add when the writer's after hours start, and the time zone that clock is read in, to app state.

    ``_SCHEMA`` creates ``app_state`` with the columns already in place when the
    table was missing entirely, so each ``ALTER`` is skipped there.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_state)")}
    for column in ("after_hours_start", "time_zone"):
        if column not in columns:
            connection.execute(f"ALTER TABLE app_state ADD COLUMN {column} TEXT")


def _add_editor_font(connection: sqlite3.Connection) -> None:
    """Add the font the writer chose for WYSIWYG text to app state.

    ``_SCHEMA`` creates ``app_state`` with the column already in place when the
    table was missing entirely, so the ``ALTER`` is skipped there.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_state)")}
    if "editor_font" not in columns:
        connection.execute("ALTER TABLE app_state ADD COLUMN editor_font TEXT")


def _add_editor_font_size(connection: sqlite3.Connection) -> None:
    """Add the size the writer chose for the editor's text to app state.

    ``_SCHEMA`` creates ``app_state`` with the column already in place when the
    table was missing entirely, so the ``ALTER`` is skipped there.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_state)")}
    if "editor_font_size" not in columns:
        connection.execute("ALTER TABLE app_state ADD COLUMN editor_font_size INTEGER")


def _add_dialogue_quotes(connection: sqlite3.Connection) -> None:
    """Add the kind of dialogue quotes the writer chose for new documents to app state.

    ``_SCHEMA`` creates ``app_state`` with the column already in place when the
    table was missing entirely, so the ``ALTER`` is skipped there.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_state)")}
    if "dialogue_quotes" not in columns:
        connection.execute("ALTER TABLE app_state ADD COLUMN dialogue_quotes TEXT")


def _add_raw_markdown_enabled(connection: sqlite3.Connection) -> None:
    """Add whether the writer has enabled raw markdown mode to app state.

    ``_SCHEMA`` creates ``app_state`` with the column already in place when the
    table was missing entirely, so the ``ALTER`` is skipped there.
    """
    columns = {row[1] for row in connection.execute("PRAGMA table_info(app_state)")}
    if "raw_markdown_enabled" not in columns:
        connection.executescript(_RAW_MARKDOWN_ENABLED_MIGRATION)


def _add_admin_role(connection: sqlite3.Connection) -> None:
    """Add whether each account is an administrator, which none of the existing ones is."""
    columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
    if "is_admin" not in columns:
        connection.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")


def _add_password_credentials(connection: sqlite3.Connection) -> None:
    """Add the credential, blocking and deletion columns, and the unique email index.

    ``executescript`` issues an implicit COMMIT before it runs, so the transaction has to
    be part of the script rather than opened by the caller. The caller stamps the version
    only once this returns, which keeps a step that fails halfway — an ``ALTER TABLE``
    before the ``CREATE UNIQUE INDEX`` — from leaving the file at the old version where
    the retry would fail on a duplicate column instead of finishing the job.
    """
    _warn_about_discarded_emails(connection)
    connection.executescript(f"BEGIN;\n{_PASSWORD_CREDENTIALS_MIGRATION}\nCOMMIT;")


_MIGRATIONS: tuple[tuple[int, Callable[[sqlite3.Connection], None]], ...] = (
    # Version 1 is the original three-table shape: what an existing database already
    # has, and what _SCHEMA below still creates for a new one. It does nothing.
    (1, lambda _connection: None),
    (2, _add_password_credentials),
    (3, _add_document_glossary),
    (4, _add_proofreading_language),
    (5, add_two_factor),
    (6, _add_chapter_list_fields),
    (7, _add_raw_markdown_enabled),
    (8, add_pending_model_work),
    (9, _add_after_hours),
    (10, _add_editor_font),
    (11, _add_editor_font_size),
    (12, add_pov_analyses),
    (13, add_ignored_pov_sentences),
    (14, accept_every_kind_of_work),
    (15, _add_dialogue_quotes),
    (16, add_exports),
    (17, share_line_spacing),
    (18, add_model_usage_table),
    (19, _add_admin_role),
    (20, add_sessions),
    (21, add_last_totp_step),
    (22, accept_every_kind_of_work),
    (23, add_credit_tables),
    (24, add_welcome_credit_addresses),
    (25, accept_every_kind_of_work),
    (26, accept_every_kind_of_work),
)

_BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id                      TEXT PRIMARY KEY,
    username                TEXT NOT NULL UNIQUE,
    email                   TEXT,
    display_name            TEXT,
    avatar_url              TEXT,
    password_hash           TEXT,
    must_change_password    INTEGER NOT NULL DEFAULT 0,
    blocked_at              TEXT,
    last_login_at           TEXT,
    credentials_changed_at  TEXT,
    deleted_at              TEXT,
    two_factor_method       TEXT CHECK (two_factor_method IN ('totp', 'email')),
    totp_secret             BLOB,
    last_totp_step          INTEGER,
    is_admin                INTEGER NOT NULL DEFAULT 0,
    created_at              TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS oauth_accounts (
    provider             TEXT,
    provider_account_id  TEXT,
    user_id              TEXT NOT NULL,
    token                BLOB,
    expires_at           TEXT,
    PRIMARY KEY (provider, provider_account_id),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_state (
    username               TEXT PRIMARY KEY,
    last_document_id       TEXT,
    panel_widths           TEXT,
    edit_mode              TEXT,
    proofreading_language  TEXT,
    chapter_list_fields    TEXT,
    raw_markdown_enabled   TEXT,
    after_hours_start      TEXT,
    time_zone              TEXT,
    editor_font            TEXT,
    editor_font_size       INTEGER,
    dialogue_quotes        TEXT,
    updated_at             TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (username) REFERENCES users (username) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS document_glossary (
    username     TEXT NOT NULL,
    document_id  TEXT NOT NULL,
    word         TEXT NOT NULL,
    PRIMARY KEY (username, document_id, word),
    FOREIGN KEY (username) REFERENCES users (username) ON DELETE CASCADE
);
"""

_SCHEMA = (
    _BASE_SCHEMA
    + TWO_FACTOR_SCHEMA_SQL
    + PENDING_WORK_SCHEMA_SQL
    + POV_ANALYSES_SCHEMA_SQL
    + IGNORED_POV_SENTENCES_SCHEMA_SQL
    + EXPORTS_SCHEMA_SQL
    + MODEL_USAGE_SCHEMA_SQL
    + CREDITS_SCHEMA_SQL
    + WELCOME_CREDITS_SCHEMA_SQL
    + SESSIONS_SCHEMA_SQL
)
