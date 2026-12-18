"""POST /api/ai/chat and POST /api/ai/analyse-pov schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """The user's prompt, and the manuscript they have open (sent to the model as-is)."""

    prompt: str = Field(min_length=1)
    document_id: str | None = None


class ChatResponse(BaseModel):
    """The model's reply."""

    reply: str


class PovRequest(BaseModel):
    """Paragraphs of one chapter as the editor holds them, and the paragraph before the first of them."""

    chapter_id: str = Field(min_length=1)
    paragraphs: list[str] = Field(min_length=1)
    preceding: str = ""


class PovProblemWire(BaseModel):
    """One break of the narrative perspective, anchored to paragraph-relative offsets."""

    start: int
    end: int
    problem: str
    explanation: str


class PovResponse(BaseModel):
    """The problems of each requested paragraph, in the order the paragraphs were sent."""

    paragraphs: list[list[PovProblemWire]]
