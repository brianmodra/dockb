"""Utterance routes — GET /api/utterances/{utterance_id} and GET /api/utterances?paragraph_id=….

The editor's speaker dialog reads one quote's whole record here: who speaks it,
how that was decided, and the evidence beside it. It finds a quote the writer
selected by reading the records of the quote's paragraph. The record is described in
``services/README_utterances.md``. Nothing here writes; a correction reaches the
graph through the chapter file's ``data-speakers`` on the next save.
"""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from dockb.controllers.auth import get_owner
from dockb.services.utterances import utterance_view

router = APIRouter(prefix="/api/utterances", tags=["utterances"])

_utterance_repo: Any = None


def get_utterance_repo() -> Any:
    return _utterance_repo


def set_utterance_repo(repo: Any) -> None:
    global _utterance_repo  # noqa: PLW0603
    _utterance_repo = repo


@router.get("")
def list_paragraph_utterances(
    paragraph_id: str,
    repo: Any = Depends(get_utterance_repo),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    if repo is None:
        raise HTTPException(status_code=503, detail="utterances_unavailable")
    return {"utterances": [utterance_view(record) for record in repo.list_paragraph_utterances(paragraph_id, owner=owner)]}


@router.get("/{utterance_id}")
def get_utterance(
    utterance_id: str,
    repo: Any = Depends(get_utterance_repo),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    if repo is None:
        raise HTTPException(status_code=503, detail="utterances_unavailable")
    record = repo.load_utterance(utterance_id, owner=owner)
    if record is None:
        raise HTTPException(status_code=404, detail=f"utterance_not_found: {utterance_id}")
    return utterance_view(record)
