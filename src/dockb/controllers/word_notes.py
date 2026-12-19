"""POST /api/word-notes — the words in a chapter that the editor marks for a second look."""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from dockb.controllers.schemas.word_notes import WordNote, WordNotesRequest, WordNotesResponse
from dockb.editor_offsets import to_editor_offset

# The longest chapters run to some 20,000 characters, so this only stops a request that is no chapter.
MAX_CHAPTER_CHARS = 500_000

router = APIRouter(prefix="/api", tags=["word-notes"])

_word_notes_service: Any = None


def get_word_notes_service() -> Any:
    return _word_notes_service


def set_word_notes_service(service: Any) -> None:
    global _word_notes_service  # noqa: PLW0603
    _word_notes_service = service


@router.post("/word-notes")
def word_notes(body: WordNotesRequest, svc: Any = Depends(get_word_notes_service)) -> WordNotesResponse:
    if svc is None:
        raise HTTPException(status_code=503, detail="word_notes_unavailable")
    if sum(map(len, body.paragraphs)) > MAX_CHAPTER_CHARS:
        raise HTTPException(status_code=422, detail=f"the text is longer than {MAX_CHAPTER_CHARS} characters")
    return WordNotesResponse(
        paragraphs=[
            [
                WordNote(
                    kind=note.kind,
                    start=to_editor_offset(text, note.start),
                    end=to_editor_offset(text, note.end),
                    message=note.message,
                )
                for note in notes
            ]
            for text, notes in zip(body.paragraphs, svc.notes(body.paragraphs, body.language), strict=True)
        ]
    )
