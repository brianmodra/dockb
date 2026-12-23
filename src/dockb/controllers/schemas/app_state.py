"""GET/PUT /api/app/state schemas — per-user editor state.

The fields are opaque storage from the backend's point of view:
``panel_widths`` is a free-form JSON object, ``edit_mode`` an open string,
``last_document_id`` a document id, ``chapter_list_fields`` the values the
chapter list shows after a title, ``raw_markdown_enabled`` whether the writer
has enabled the raw markdown mode in Settings, ``after_hours_start`` the
``HH:MM`` time model work may start, ``time_zone`` the IANA zone that time is
read in, ``editor_font`` the font WYSIWYG text is shown in,
``editor_font_size`` the size of the editor's text in pixels, and ``dialogue_quotes``
the kind of quote a new document puts its dialogue in. See ``README_auth.md`` §3.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from dockb.dialogue_quotes import DialogueQuotes
from dockb.services.after_hours import parse_after_hours_start, parse_time_zone

ChapterListField = Literal["pov", "word_count", "percentage"]
EditorFont = Literal[
    "courier",
    "andrea-typed",
    "victoria",
    "splendid",
    "monospace",
    "jmh-typewriter",
    "alte-haas-grotesk",
    "liberation-sans",
    "latin-modern-sans",
]


class AppStateRequest(BaseModel):
    """PUT /api/app/state request body; every field is optional, and an absent one is left as stored."""

    last_document_id: str | None = None
    panel_widths: dict[str, int] | None = None
    edit_mode: str | None = None
    chapter_list_fields: list[ChapterListField] | None = None
    raw_markdown_enabled: bool | None = None
    after_hours_start: str | None = None
    time_zone: str | None = None
    editor_font: EditorFont | None = None
    editor_font_size: int | None = Field(default=None, ge=8, le=72)
    dialogue_quotes: DialogueQuotes | None = None

    @field_validator("after_hours_start")
    @classmethod
    def _is_a_time(cls, value: str | None) -> str | None:
        if value is not None:
            parse_after_hours_start(value)
        return value

    @field_validator("time_zone")
    @classmethod
    def _is_a_time_zone(cls, value: str | None) -> str | None:
        if value is not None:
            parse_time_zone(value)
        return value


class AppStateResponse(BaseModel):
    """GET/PUT /api/app/state payload."""

    last_document_id: str | None = None
    panel_widths: dict[str, int] | None = None
    edit_mode: str | None = None
    chapter_list_fields: list[ChapterListField] | None = None
    raw_markdown_enabled: bool | None = None
    after_hours_start: str | None = None
    time_zone: str | None = None
    editor_font: EditorFont | None = None
    editor_font_size: int | None = None
    dialogue_quotes: DialogueQuotes | None = None
