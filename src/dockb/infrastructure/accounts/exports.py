"""The writer's export templates, contact details, and which template each document was last exported with.

Rows are keyed by ``users.id``. Template settings are kept as the JSON text they
are given; the service validates them on both sides.
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass

from dockb.exceptions import DuplicateTemplateNameError
from dockb.export.contact import ContactDetails

EXPORTS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS export_templates (
    id        TEXT PRIMARY KEY,
    user_id   TEXT NOT NULL,
    name      TEXT NOT NULL,
    name_key  TEXT NOT NULL,
    settings  TEXT NOT NULL,
    UNIQUE (user_id, name_key),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS contact_details (
    user_id     TEXT PRIMARY KEY,
    legal_name  TEXT NOT NULL,
    address     TEXT NOT NULL,
    email       TEXT NOT NULL,
    phone       TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS last_export_templates (
    user_id      TEXT NOT NULL,
    document_id  TEXT NOT NULL,
    template_id  TEXT NOT NULL,
    PRIMARY KEY (user_id, document_id),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (template_id) REFERENCES export_templates (id) ON DELETE CASCADE
);
"""


def add_exports(connection: sqlite3.Connection) -> None:
    """Add the export tables to an existing database."""
    connection.executescript(EXPORTS_SCHEMA_SQL)


def share_line_spacing(connection: sqlite3.Connection) -> None:
    """Give each stored template one line spacing, the body's, in place of one for each kind of paragraph."""
    connection.execute("""
        UPDATE export_templates SET settings = json_remove(
            json_set(
                settings,
                '$.line_spacing',
                json(coalesce(json_extract(settings, '$.body.line_spacing'), '{"kind":"multiple","value":2}'))
            ),
            '$.body.line_spacing',
            '$.first_paragraph.line_spacing',
            '$.reading_quote.line_spacing',
            '$.writing_quote.line_spacing',
            '$.chapter_heading_style.line_spacing',
            '$.scene_break_style.line_spacing'
        )
        """)


@dataclass(frozen=True)
class StoredTemplate:
    """One of a writer's templates, with its *settings* as JSON."""

    id: str
    name: str
    settings: str


class ExportStoreMixin:
    """Accessors for export templates and contact details, for AccountStore. Every one but the last is scoped to an account."""

    def _connect(self) -> sqlite3.Connection:
        raise NotImplementedError

    def list_export_templates(self, user_id: str) -> list[StoredTemplate]:
        """The account's templates by name, ignoring case."""
        rows = self._export_rows("SELECT id, name, settings FROM export_templates WHERE user_id = ? ORDER BY name_key", (user_id,))
        return [StoredTemplate(**row) for row in rows]

    def get_export_template(self, user_id: str, template_id: str) -> StoredTemplate | None:
        """One of the account's templates, or None when it has no such template."""
        rows = self._export_rows("SELECT id, name, settings FROM export_templates WHERE user_id = ? AND id = ?", (user_id, template_id))
        return StoredTemplate(**rows[0]) if rows else None

    def add_export_template(self, user_id: str, template: StoredTemplate) -> None:
        """Keep a new template; raises DuplicateTemplateNameError when the account has one of that name in any case."""
        self._write_template(
            template.name,
            "INSERT INTO export_templates (id, user_id, name, name_key, settings) VALUES (?, ?, ?, ?, ?)",
            (template.id, user_id, template.name, template.name.casefold(), template.settings),
        )

    def replace_export_template(self, user_id: str, template: StoredTemplate) -> bool:
        """Store *template* over the one with its id, reporting whether the account has it; a taken name raises here too."""
        return self._write_template(
            template.name,
            "UPDATE export_templates SET name = ?, name_key = ?, settings = ? WHERE user_id = ? AND id = ?",
            (template.name, template.name.casefold(), template.settings, user_id, template.id),
        )

    def delete_export_template(self, user_id: str, template_id: str) -> bool:
        """Remove a template, reporting whether the account had it."""
        return self._write_export_row("DELETE FROM export_templates WHERE user_id = ? AND id = ?", (user_id, template_id))

    def get_contact_details(self, user_id: str) -> ContactDetails:
        """The account's contact details, all empty before they are first set."""
        rows = self._export_rows("SELECT legal_name, address, email, phone FROM contact_details WHERE user_id = ?", (user_id,))
        return ContactDetails(**rows[0]) if rows else ContactDetails()

    def set_contact_details(self, user_id: str, contact: ContactDetails) -> None:
        """Replace the account's contact details."""
        self._write_export_row(
            """
            INSERT INTO contact_details (user_id, legal_name, address, email, phone)
            VALUES (:user_id, :legal_name, :address, :email, :phone)
            ON CONFLICT (user_id) DO UPDATE SET
                legal_name = excluded.legal_name, address = excluded.address, email = excluded.email, phone = excluded.phone
            """,
            {"user_id": user_id, **asdict(contact)},
        )

    def get_last_export_template(self, user_id: str, document_id: str) -> str | None:
        """The id of the writer's own template the document was last exported with, or None when there is none."""
        rows = self._export_rows(
            "SELECT template_id FROM last_export_templates WHERE user_id = ? AND document_id = ?", (user_id, document_id)
        )
        return str(rows[0]["template_id"]) if rows else None

    def set_last_export_template(self, user_id: str, document_id: str, template_id: str) -> None:
        """Record that the document was exported with the template, if the account still has it."""
        self._write_export_row(
            """
            INSERT INTO last_export_templates (user_id, document_id, template_id)
            SELECT user_id, ?, id FROM export_templates WHERE user_id = ? AND id = ?
            ON CONFLICT (user_id, document_id) DO UPDATE SET template_id = excluded.template_id
            """,
            (document_id, user_id, template_id),
        )

    def forget_last_export_template(self, document_id: str) -> None:
        """Remove the record of the template the document was last exported with."""
        self._write_export_row("DELETE FROM last_export_templates WHERE document_id = ?", (document_id,))

    def _write_template(self, name: str, statement: str, values: tuple[str, ...]) -> bool:
        try:
            return self._write_export_row(statement, values)
        except sqlite3.IntegrityError as exc:
            if "name_key" in str(exc):
                raise DuplicateTemplateNameError(name) from exc
            raise

    def _write_export_row(self, statement: str, values: tuple[str, ...] | dict[str, str]) -> bool:
        """Run one write and report whether it touched a row."""
        connection = self._connect()
        try:
            with connection:
                return connection.execute(statement, values).rowcount > 0
        finally:
            connection.close()

    def _export_rows(self, query: str, values: tuple[str, ...]) -> list[dict[str, str]]:
        connection = self._connect()
        try:
            return [dict(row) for row in connection.execute(query, values)]
        finally:
            connection.close()
