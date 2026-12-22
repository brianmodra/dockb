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
    # The positions in `paragraphs` of those that come straight after a scene break.
    scene_starts: list[int] = Field(default_factory=list)


class PovProblemWire(BaseModel):
    """One break of the narrative perspective, anchored to paragraph-relative offsets."""

    start: int
    end: int
    problem: str
    explanation: str
    ignored: bool
    suggestion: str
    examples: list[str]


class IgnorePovSentenceRequest(BaseModel):
    """A sentence, word for word, whose problems the writer ignores or stops ignoring."""

    chapter_id: str = Field(min_length=1)
    sentence: str = Field(min_length=1)
    ignored: bool


class IgnorePovSentenceResponse(BaseModel):
    """Whether the sentence is ignored now."""

    ignored: bool


class PovResultsRequest(BaseModel):
    """Every paragraph of a chapter as the editor holds it."""

    chapter_id: str = Field(min_length=1)
    paragraphs: list[str]


class KnownPovWire(BaseModel):
    """Whether a paragraph's text as it stands was judged, and the problems to show in it."""

    analysed: bool
    problems: list[PovProblemWire]


class PovResultsResponse(BaseModel):
    """What is known of each paragraph, in the order the paragraphs were sent."""

    paragraphs: list[KnownPovWire]


class PovResponse(BaseModel):
    """The problems of each requested paragraph, in the order the paragraphs were sent."""

    paragraphs: list[list[PovProblemWire]]
