"""Chapter request / response schemas."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from dockb.controllers.schemas.nodes import ChapterAttrs


class ChapterRelations(BaseModel):
    """Relations block accepted by POST /api/chapters."""

    document_id: str
    after_chapter_id: str | None = None


class NewChapterAttrs(ChapterAttrs):
    """A new chapter's attributes; a Character chapter may also carry who the character is."""

    first_name: str = ""
    surname: str = ""
    age: int | None = Field(default=None, ge=0)
    location: str = ""
    gender: Literal["male", "female"] | None = None


class CreateChapterRequest(BaseModel):
    """POST /api/chapters request body."""

    attrs: NewChapterAttrs
    relations: ChapterRelations


class UpdateChapterRequest(BaseModel):
    """PUT /api/chapters/{id} request body."""

    attrs: ChapterAttrs


class ReorderChapterRequest(BaseModel):
    """POST /api/chapters/{id}/reorder request body."""

    after_chapter_id: str | None = None


class RenumberChaptersRequest(BaseModel):
    """POST /api/chapters/renumber request body.

    ``start`` is the number the first chapter takes: 1 by default, 0 when the
    writer counts from zero.
    """

    document_id: str
    start: int = Field(default=1, ge=0)


class ChapterImportSummaryWire(BaseModel):
    """What a save imported into the graph (omitted on read-only GETs)."""

    created: bool
    changed: int
    added: int
    deleted: int
    warnings: list[str] = Field(default_factory=list)


class ChapterDocumentRequest(BaseModel):
    """PUT /api/chapters/{id}/document request body — the editor's loose text."""

    content: str


class ChapterDocumentResponse(BaseModel):
    """GET/PUT /api/chapters/{id}/document response — canonical text plus change summary."""

    content: str
    summary: ChapterImportSummaryWire | None = None
    warnings: list[str] = Field(default_factory=list)


class CharacterAttributesWire(BaseModel):
    """GET response and PUT body of /api/chapters/{id}/character; a field left out of a PUT is cleared."""

    first_name: str = ""
    middle_names: list[str] = Field(default_factory=list)
    surname: str = ""
    nicknames: list[str] = Field(default_factory=list)
    age: int | None = Field(default=None, ge=0)
    location: str = ""
    gender: Literal["male", "female"] | None = None


class PovRequest(BaseModel):
    """POST /api/chapters/{id}/pov request body — the typed character name."""

    name: str = ""


class PovCharacterWire(BaseModel):
    """The POV character the chapter is written from."""

    id: str
    title: str


class PovResponse(BaseModel):
    """POST /api/chapters/{id}/pov response.

    ``applied`` is True when the pov was set (``pov`` names the character) or
    cleared (``pov`` null). False means nothing was applied: ``warning`` says
    why, and ``pov`` carries the suggested character when there is one.
    """

    applied: bool
    pov: PovCharacterWire | None = None
    warning: str | None = None
    suggestion: str | None = None
