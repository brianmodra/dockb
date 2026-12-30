"""Document request / response schemas.

A Document is **not** a ProseMirror node.  It is plain JSON with ``attrs``
and a flat list of chapter summaries (attrs only, no child content).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from dockb.controllers.schemas.nodes import ChapterSummary
from dockb.dialogue_quotes import DEFAULT_DIALOGUE_QUOTES, DialogueQuotes
from dockb.narrative_perspectives import validate_narrative_perspective
from dockb.titles import validate_segment


class DocumentAttrs(BaseModel):
    """Attributes carried on a document.

    ``id`` is optional here: POST endpoints require it, PUT endpoints treat
    it as optional (validated at the controller layer).  ``extra='allow'``
    ensures future fields (premise, elevator_pitch, …) flow through.
    ``dialogue_quotes`` and ``header_name`` are None only in a request that leaves them out.
    """

    model_config = ConfigDict(extra="allow")

    id: str | None = None
    title: str = Field(min_length=1)
    author: str
    narrative_perspective: str = ""
    nightly_attribution: bool = False
    nightly_pov_analysis: bool = False
    nightly_passage_index: bool = False
    nightly_voice_analysis: bool = False
    pov_suggestions: bool = False
    dialogue_quotes: DialogueQuotes | None = None
    header_name: str | None = None

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        """Reject a title that is blank or could escape the document directory."""
        if not value.strip():
            raise ValueError("title must not be blank")
        validate_segment(value)
        return value

    @field_validator("narrative_perspective")
    @classmethod
    def narrative_perspective_known(cls, value: str) -> str:
        """Reject a perspective that is neither empty nor a known code."""
        return validate_narrative_perspective(value)


class DocumentResponse(BaseModel):
    """GET /api/documents/{id} response (plain JSON, not ProseMirror)."""

    attrs: DocumentAttrs
    chapter_summaries: list[ChapterSummary]


class DocumentSummary(BaseModel):
    """Summary returned by GET /api/documents (list endpoint)."""

    id: str
    title: str
    author: str
    narrative_perspective: str = ""
    nightly_attribution: bool = False
    nightly_pov_analysis: bool = False
    nightly_passage_index: bool = False
    nightly_voice_analysis: bool = False
    pov_suggestions: bool = False
    dialogue_quotes: DialogueQuotes = DEFAULT_DIALOGUE_QUOTES
    header_name: str = ""


class DocumentInfo(BaseModel):
    """GET /api/documents/{id}/info response — statistics about a document.

    Begins with the word count; further statistics are added here as they are
    needed.
    """

    word_count: int


class NarrativePerspective(BaseModel):
    """One selectable narrative perspective: a stable code and its label."""

    code: str
    label: str


class NarrativePerspectivesResponse(BaseModel):
    """GET /api/documents/narrative-perspectives response."""

    perspectives: list[NarrativePerspective]


class CreateDocumentRequest(BaseModel):
    """POST /api/documents request body."""

    attrs: DocumentAttrs


class UpdateDocumentRequest(BaseModel):
    """PUT /api/documents/{id} request body."""

    attrs: DocumentAttrs
