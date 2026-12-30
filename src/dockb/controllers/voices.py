"""Voice routes: analyse how characters speak, and answer what is known about it."""

# pylint: disable=invalid-name,global-statement

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from dockb.controllers.auth import get_current_user, get_owner
from dockb.services.ai_chat import MissingApiKeyError
from dockb.services.voice_analysis import CharacterVoice, VoiceAnalysisRunningError, VoiceNotFoundError

router = APIRouter(prefix="/api/documents", tags=["voices"])

_voice_analysis: Any = None


def get_voice_analysis() -> Any:
    """The analysis that the application was composed with."""
    if _voice_analysis is None:
        raise HTTPException(status_code=503, detail="voice_analysis_unavailable")
    return _voice_analysis


def set_voice_analysis(analysis: Any) -> None:
    """Give the routes their analysis."""
    global _voice_analysis  # noqa: PLW0603
    _voice_analysis = analysis


class VoiceAnalysisRequest(BaseModel):
    """Whose voice to analyse; None means every character's."""

    character_id: str | None = None


@router.post("/{document_id}/voice-analysis", status_code=202)
def start_voice_analysis(
    document_id: str,
    body: VoiceAnalysisRequest,
    analysis: Any = Depends(get_voice_analysis),
    owner: str = Depends(get_owner),
    _user: str = Depends(get_current_user),
) -> dict[str, bool]:
    """Start an analysis in the background."""
    try:
        analysis.start(document_id, body.character_id, owner=owner)
    except VoiceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="voice_not_found") from exc
    except VoiceAnalysisRunningError as exc:
        raise HTTPException(status_code=409, detail="voice_analysis_running: a voice analysis is already running") from exc
    except MissingApiKeyError as exc:
        raise HTTPException(status_code=503, detail="ai_key_missing: the server has no key for the AI service") from exc
    return {"started": True}


@router.get("/{document_id}/voice-analysis")
def voice_analysis_progress(
    document_id: str,
    analysis: Any = Depends(get_voice_analysis),
    owner: str = Depends(get_owner),
    _user: str = Depends(get_current_user),
) -> dict[str, Any]:
    """How far the document's latest analysis has got."""
    return asdict(analysis.progress(document_id, owner=owner))


@router.get("/{document_id}/voices")
def voices(
    document_id: str,
    character_id: str | None = None,
    analysis: Any = Depends(get_voice_analysis),
    owner: str = Depends(get_owner),
    _user: str = Depends(get_current_user),
) -> dict[str, Any]:
    """How the analysed characters speak, and where that wavers."""
    try:
        found = analysis.voices(document_id, character_id, owner=owner)
    except VoiceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="voice_not_found") from exc
    return {"voices": [_voice_wire(voice) for voice in found]}


def _voice_wire(voice: CharacterVoice) -> dict[str, Any]:
    return {
        "character_id": voice.character_id,
        "title": voice.title,
        "description": voice.description,
        "analysed_at": voice.analysed_at.isoformat(),
        "unscored_lines": voice.unscored_lines,
        "wavering": [
            {
                "utterance_id": found.line.utterance_id,
                "chapter_id": found.line.chapter_id,
                "paragraph_id": found.line.paragraph_id,
                "text": found.line.text,
                "note": found.note,
            }
            for found in voice.wavering
        ],
    }
