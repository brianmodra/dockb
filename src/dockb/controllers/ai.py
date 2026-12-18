"""AI routes — POST /api/ai/chat, POST /api/ai/analyse-pov and POST /api/ai/pov-results.

Chat is one editor prompt in, one model reply out. The prompt is sent to the model
as-is; the request's document_id (the manuscript the editor has open) rides in
the call's instructions, never inside the prompt text. The OPENAI_API_KEY never
leaves the server.
"""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from dockb.controllers.auth import get_owner
from dockb.controllers.schemas.ai import (
    ChatRequest,
    ChatResponse,
    KnownPovWire,
    PovProblemWire,
    PovRequest,
    PovResponse,
    PovResultsRequest,
    PovResultsResponse,
)
from dockb.controllers.word_notes import MAX_CHAPTER_CHARS
from dockb.exceptions import ChapterNotFoundError
from dockb.services.ai_chat import MissingApiKeyError
from dockb.services.pov_analysis import NoNarrativePerspectiveError, PovProblem

# The editor sends batches of about 8,000 characters, so only a runaway paragraph comes near this.
MAX_POV_CHARS = 50_000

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
    try:
        reply = svc.complete(body.prompt, owner, document_id=body.document_id)
    except MissingApiKeyError as exc:
        raise HTTPException(status_code=503, detail=f"ai_key_missing: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ai_unavailable: {exc}") from exc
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
        results = svc.analyse(body.chapter_id, body.paragraphs, body.preceding, owner=owner)
    except ChapterNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {exc}") from exc
    except NoNarrativePerspectiveError as exc:
        raise HTTPException(status_code=409, detail=f"no_narrative_perspective: {exc}") from exc
    except MissingApiKeyError as exc:
        raise HTTPException(status_code=503, detail=f"ai_key_missing: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"ai_unavailable: {exc}") from exc
    return PovResponse(paragraphs=[_problems_wire(problems) for problems in results])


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
        paragraphs=[KnownPovWire(analysed=paragraph.analysed, problems=_problems_wire(paragraph.problems)) for paragraph in known]
    )


def _problems_wire(problems: list[PovProblem]) -> list[PovProblemWire]:
    return [PovProblemWire(start=found.start, end=found.end, problem=found.problem, explanation=found.explanation) for found in problems]
