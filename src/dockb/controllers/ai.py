"""AI routes — POST /api/ai/chat, and the point-of-view routes.

Chat is one editor prompt in, one model reply out. The prompt is sent to the model
as-is; the request's document_id (the manuscript the editor has open) rides in
the call's instructions, never inside the prompt text. The OPENAI_API_KEY never
leaves the server.
"""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

import logging
import math
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from dockb.controllers.auth import get_owner
from dockb.controllers.schemas.ai import (
    ChatRequest,
    ChatResponse,
    IgnorePovSentenceRequest,
    IgnorePovSentenceResponse,
    KnownPovWire,
    PovProblemWire,
    PovRequest,
    PovResponse,
    PovResultsRequest,
    PovResultsResponse,
)
from dockb.controllers.word_notes import MAX_CHAPTER_CHARS
from dockb.editor_offsets import to_editor_offset
from dockb.exceptions import ChapterNotFoundError
from dockb.services.ai_chat import ChatLimitReachedError, MissingApiKeyError
from dockb.services.pov_analysis import NoNarrativePerspectiveError, PovProblem

# The editor sends batches of about 8,000 characters, so only a runaway paragraph comes near this.
MAX_POV_CHARS = 50_000
MAX_PROMPT_CHARS = 50_000

# The cause stays in the server's log, because it can describe the server's set-up or its OpenAI account.
_KEY_MISSING = "ai_key_missing: the server has no key for the AI service"
_UNAVAILABLE = "ai_unavailable: the AI service gave no usable answer; try again later"

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ai", tags=["ai"])

_ai_service: Any = None


def get_ai_service() -> Any:
    return _ai_service


def set_ai_service(service: Any) -> None:
    global _ai_service  # noqa: PLW0603
    _ai_service = service


_pov_service: Any = None


def get_pov_service() -> Any:
    return _pov_service


def set_pov_service(service: Any) -> None:
    global _pov_service  # noqa: PLW0603
    _pov_service = service


@router.post("/chat")
def chat(
    body: ChatRequest,
    svc: Any = Depends(get_ai_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    if svc is None:
        raise HTTPException(status_code=503, detail="ai_service_unavailable")
    if len(body.prompt) > MAX_PROMPT_CHARS:
        raise HTTPException(status_code=422, detail=f"the prompt is longer than {MAX_PROMPT_CHARS} characters")
    try:
        reply = svc.complete(body.prompt, owner, document_id=body.document_id)
    except ChatLimitReachedError as exc:
        raise HTTPException(
            status_code=429,
            detail=f"ai_chat_limit: no chat requests are left for now; try again in {_hours_and_minutes(exc.retry_after)}",
            headers={"Retry-After": str(math.ceil(exc.retry_after))},
        ) from exc
    except MissingApiKeyError as exc:
        raise HTTPException(status_code=503, detail=_KEY_MISSING) from exc
    except Exception as exc:
        logger.exception("The AI call failed")
        raise HTTPException(status_code=502, detail=_UNAVAILABLE) from exc
    return ChatResponse(reply=reply).model_dump()


@router.post("/analyse-pov")
def analyse_pov(
    body: PovRequest,
    svc: Any = Depends(get_pov_service),
    owner: str = Depends(get_owner),
) -> PovResponse:
    if svc is None:
        raise HTTPException(status_code=503, detail="pov_service_unavailable")
    if len(body.preceding) + sum(map(len, body.paragraphs)) > MAX_POV_CHARS:
        raise HTTPException(status_code=422, detail=f"the text is longer than {MAX_POV_CHARS} characters")
    try:
        results = svc.analyse(body.chapter_id, body.paragraphs, body.preceding, owner=owner, scene_starts=body.scene_starts)
    except ChapterNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {exc}") from exc
    except NoNarrativePerspectiveError as exc:
        raise HTTPException(status_code=409, detail=f"no_narrative_perspective: {exc}") from exc
    except MissingApiKeyError as exc:
        raise HTTPException(status_code=503, detail=_KEY_MISSING) from exc
    except Exception as exc:
        logger.exception("The AI call failed")
        raise HTTPException(status_code=502, detail=_UNAVAILABLE) from exc
    return PovResponse(paragraphs=list(map(_problems_wire, body.paragraphs, results)))


@router.post("/pov-results")
def pov_results(
    body: PovResultsRequest,
    svc: Any = Depends(get_pov_service),
    owner: str = Depends(get_owner),
) -> PovResultsResponse:
    if svc is None:
        raise HTTPException(status_code=503, detail="pov_service_unavailable")
    if sum(map(len, body.paragraphs)) > MAX_CHAPTER_CHARS:
        raise HTTPException(status_code=422, detail=f"the text is longer than {MAX_CHAPTER_CHARS} characters")
    try:
        known = svc.remembered(body.chapter_id, body.paragraphs, owner=owner)
    except ChapterNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {exc}") from exc
    return PovResultsResponse(
        paragraphs=[
            KnownPovWire(analysed=paragraph.analysed, problems=_problems_wire(text, paragraph.problems))
            for text, paragraph in zip(body.paragraphs, known, strict=True)
        ]
    )


@router.put("/ignored-pov-sentences")
def ignore_pov_sentence(
    body: IgnorePovSentenceRequest,
    svc: Any = Depends(get_pov_service),
    owner: str = Depends(get_owner),
) -> IgnorePovSentenceResponse:
    if svc is None:
        raise HTTPException(status_code=503, detail="pov_service_unavailable")
    if len(body.sentence) > MAX_POV_CHARS:
        raise HTTPException(status_code=422, detail=f"the text is longer than {MAX_POV_CHARS} characters")
    try:
        svc.set_ignored(body.chapter_id, body.sentence, body.ignored, owner=owner)
    except ChapterNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {exc}") from exc
    return IgnorePovSentenceResponse(ignored=body.ignored)


def _problems_wire(text: str, problems: list[PovProblem]) -> list[PovProblemWire]:
    return [
        PovProblemWire(
            start=to_editor_offset(text, found.start),
            end=to_editor_offset(text, found.end),
            problem=found.problem,
            explanation=found.explanation,
            ignored=found.ignored,
            suggestion=found.suggestion,
            examples=list(found.examples),
        )
        for found in problems
    ]


def _hours_and_minutes(seconds: float) -> str:
    """*seconds* in words, rounded up to a whole minute so that waiting this long is enough."""
    hours, minutes = divmod(math.ceil(seconds / 60), 60)
    counted = [(hours, "hour"), (minutes, "minute")]
    return " ".join(f"{count} {unit}{'' if count == 1 else 's'}" for count, unit in counted if count)
