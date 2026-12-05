"""GET/PUT /api/app/state schemas — per-user editor state.

The fields are opaque storage from the backend's point of view:
``panel_widths`` is a free-form JSON object, ``edit_mode`` an open string,
``last_document_id`` a document id, ``chapter_list_fields`` the values the
chapter list shows after a title, ``raw_markdown_enabled`` whether the writer
has enabled the raw markdown mode in Settings. See ``README_auth.md`` §3.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

ChapterListField = Literal["pov", "word_count"]


class AppStateRequest(BaseModel):
    """PUT /api/app/state request body; every field is optional, and an absent one is left as stored."""

    last_document_id: str | None = None
    panel_widths: dict[str, int] | None = None
    edit_mode: str | None = None
    chapter_list_fields: list[ChapterListField] | None = None
    raw_markdown_enabled: bool | None = None


class AppStateResponse(BaseModel):
    """GET/PUT /api/app/state payload."""

    last_document_id: str | None = None
    panel_widths: dict[str, int] | None = None
    edit_mode: str | None = None
    chapter_list_fields: list[ChapterListField] | None = None
    raw_markdown_enabled: bool | None = None
