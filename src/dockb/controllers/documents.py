"""Document CRUD routes."""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from dockb.controllers.auth import get_owner
from dockb.controllers.chapters import get_ch_service
from dockb.controllers.notifications import get_session_context, mutation_response
from dockb.controllers.schemas.documents import (
    CreateDocumentRequest,
    DocumentAttrs,
    DocumentInfo,
    NarrativePerspective,
    NarrativePerspectivesResponse,
    UpdateDocumentRequest,
)
from dockb.controllers.serializers import serialize_document
from dockb.exceptions import DocumentOwnershipError, DuplicateTitleError
from dockb.narrative_perspectives import NARRATIVE_PERSPECTIVES
from dockb.services.session_context import SessionContext

router = APIRouter(prefix="/api/documents", tags=["documents"])

_doc_service: Any = None


def get_doc_service() -> Any:
    return _doc_service


def set_doc_service(service: Any) -> None:
    global _doc_service  # noqa: PLW0603
    _doc_service = service


@router.get("")
def list_documents(
    svc: Any = Depends(get_doc_service),
    owner: str = Depends(get_owner),
) -> Any:
    summaries = svc.list_all(owner=owner)
    return [
        {
            "attrs": {
                "id": s["id"],
                "title": s["title"],
                "author": s["author"],
                "narrative_perspective": s["narrative_perspective"],
                "nightly_attribution": s["nightly_attribution"],
                "nightly_pov_analysis": s["nightly_pov_analysis"],
                "nightly_passage_index": s["nightly_passage_index"],
                "nightly_voice_analysis": s["nightly_voice_analysis"],
                "pov_suggestions": s["pov_suggestions"],
                "dialogue_quotes": s["dialogue_quotes"],
                "header_name": s["header_name"],
            },
            "chapter_summaries": [],
        }
        for s in summaries
    ]


@router.get("/narrative-perspectives", response_model=NarrativePerspectivesResponse)
def list_narrative_perspectives() -> NarrativePerspectivesResponse:
    return NarrativePerspectivesResponse(
        perspectives=[NarrativePerspective(code=code, label=label) for code, label in NARRATIVE_PERSPECTIVES]
    )


@router.post("")
def create_document(
    body: CreateDocumentRequest,
    svc: Any = Depends(get_doc_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    if body.attrs.id is None:
        raise HTTPException(status_code=422, detail="attrs.id is required")
    try:
        svc.create(
            document_id=body.attrs.id,
            title=body.attrs.title,
            author=body.attrs.author,
            owner=owner,
            narrative_perspective=body.attrs.narrative_perspective,
            nightly_attribution=body.attrs.nightly_attribution,
            nightly_pov_analysis=body.attrs.nightly_pov_analysis,
            nightly_passage_index=body.attrs.nightly_passage_index,
            nightly_voice_analysis=body.attrs.nightly_voice_analysis,
            pov_suggestions=body.attrs.pov_suggestions,
            dialogue_quotes=body.attrs.dialogue_quotes,
            header_name=body.attrs.header_name,
        )
    except DuplicateTitleError as exc:
        raise HTTPException(status_code=409, detail=f"document_title_conflict: {exc}") from exc
    except DocumentOwnershipError as exc:
        # A session resolves to an account, so this is a fault of ours rather than
        # something the caller did; saying so keeps a broken session from looking
        # like a document that could not be created.
        raise HTTPException(status_code=500, detail=f"document_ownership_unavailable: {exc}") from exc
    return mutation_response(session_context).model_dump()


@router.get("/{document_id}")
def get_document(
    document_id: str,
    svc: Any = Depends(get_doc_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    doc = svc.open(document_id, owner=owner)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"document_not_found: {document_id}")
    return serialize_document(doc)


@router.get("/{document_id}/attrs", response_model=DocumentAttrs)
def get_document_attrs(
    document_id: str,
    svc: Any = Depends(get_doc_service),
    owner: str = Depends(get_owner),
) -> Any:
    attrs = svc.get_attrs(document_id, owner=owner)
    if attrs is None:
        raise HTTPException(status_code=404, detail=f"document_not_found: {document_id}")
    return attrs


@router.get("/{document_id}/info", response_model=DocumentInfo)
def get_document_info(
    document_id: str,
    svc: Any = Depends(get_doc_service),
    owner: str = Depends(get_owner),
) -> DocumentInfo:
    info = svc.get_info(document_id, owner=owner)
    if info is None:
        raise HTTPException(status_code=404, detail=f"document_not_found: {document_id}")
    return DocumentInfo(**info)


@router.put("/{document_id}")
def update_document(
    document_id: str,
    body: UpdateDocumentRequest,
    svc: Any = Depends(get_doc_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    try:
        doc = svc.update(
            document_id=document_id,
            title=body.attrs.title,
            author=body.attrs.author,
            owner=owner,
            narrative_perspective=body.attrs.narrative_perspective,
            nightly_attribution=body.attrs.nightly_attribution,
            nightly_pov_analysis=body.attrs.nightly_pov_analysis,
            nightly_passage_index=body.attrs.nightly_passage_index,
            nightly_voice_analysis=body.attrs.nightly_voice_analysis,
            pov_suggestions=body.attrs.pov_suggestions,
            dialogue_quotes=body.attrs.dialogue_quotes,
            header_name=body.attrs.header_name,
        )
    except DuplicateTitleError as exc:
        raise HTTPException(status_code=409, detail=f"document_title_conflict: {exc}") from exc
    if doc is None:
        raise HTTPException(status_code=404, detail=f"document_not_found: {document_id}")
    return mutation_response(session_context).model_dump()


@router.delete("/{document_id}")
def delete_document(
    document_id: str,
    svc: Any = Depends(get_doc_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    deleted = svc.delete(document_id, owner=owner)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"document_not_found: {document_id}")
    return mutation_response(session_context).model_dump()


@router.get("/{document_id}/word-frequency")
def get_word_frequency(
    document_id: str,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    """The names, words, and phrases the document's manuscript chapters use most, and the words they repeat close together."""
    report: dict[str, Any] | None = svc.word_frequency(document_id, owner=owner)
    if report is None:
        raise HTTPException(status_code=404, detail=f"document_not_found: {document_id}")
    return report


@router.get("/{document_id}/characters/match")
def match_character(
    document_id: str,
    name: str = "",
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    """Name the character *name* matches in the document, without changing anything."""
    return {"character": svc.match_character(document_id, name, owner=owner)}
