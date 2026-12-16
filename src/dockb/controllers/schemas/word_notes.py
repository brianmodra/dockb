"""Word-note wire schemas — a chapter's paragraphs in, each paragraph's notes out."""

from __future__ import annotations

from pydantic import BaseModel


class WordNotesRequest(BaseModel):
    """The paragraphs to read, and the language they are written in."""

    paragraphs: list[str]
    language: str


class WordNote(BaseModel):
    """One note, anchored to paragraph-relative offsets."""

    kind: str
    start: int
    end: int
    message: str


class WordNotesResponse(BaseModel):
    """The notes of each requested paragraph, in the order the paragraphs were sent."""

    paragraphs: list[list[WordNote]]
