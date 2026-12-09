"""Chapter CRUD routes."""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from dockb.controllers.auth import get_owner
from dockb.controllers.notifications import get_session_context, mutation_response
from dockb.controllers.schemas.chapters import (
    ChapterDocumentRequest,
    ChapterDocumentResponse,
    ChapterImportSummaryWire,
    CharacterAttributesWire,
    CreateChapterRequest,
    PovRequest,
    PovResponse,
    RenumberChaptersRequest,
    ReorderChapterRequest,
    UpdateChapterRequest,
)
from dockb.controllers.serializers import serialize_chapter
from dockb.exceptions import (
    ChapterAfterNotFoundError,
    ChapterAnalysisUnavailableError,
    ChapterCategoryMismatchError,
    DocumentNotFoundError,
    DuplicateTitleError,
)
from dockb.services.chapter_front_matter import CharacterAttributes
from dockb.services.session_context import SessionContext

router = APIRouter(prefix="/api/chapters", tags=["chapters"])

_ch_service: Any = None


def get_ch_service() -> Any:
    return _ch_service


def set_ch_service(service: Any) -> None:
    global _ch_service  # noqa: PLW0603
    _ch_service = service


@router.get("")
def list_chapters(
    document: str,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> Any:
    return svc.list_by_document(document, owner=owner)


@router.post("")
def create_chapter(
    body: CreateChapterRequest,
    svc: Any = Depends(get_ch_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    if body.attrs.id is None:
        raise HTTPException(status_code=422, detail="attrs.id is required")
    try:
        svc.create(
            chapter_id=body.attrs.id,
            title=body.attrs.title,
            document_id=body.relations.document_id,
            after_chapter_id=body.relations.after_chapter_id,
            category=body.attrs.category,
            owner=owner,
            first_name=body.attrs.first_name,
            surname=body.attrs.surname,
            age=body.attrs.age,
            location=body.attrs.location,
            gender=body.attrs.gender,
        )
    except ChapterAfterNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"after_chapter_not_found: {exc}") from exc
    except DocumentNotFoundError as exc:
        # A document of another account's is reported as one that does not exist,
        # which is what it is to this caller.
        raise HTTPException(status_code=404, detail=f"document_not_found: {exc}") from exc
    except DuplicateTitleError as exc:
        raise HTTPException(status_code=409, detail=f"chapter_title_conflict: {exc}") from exc
    return mutation_response(session_context).model_dump()


@router.post("/renumber")
def renumber_chapters(
    body: RenumberChaptersRequest,
    svc: Any = Depends(get_ch_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    """Renumber every act chapter of the document, from *start*, in display order."""
    try:
        renames = svc.renumber(body.document_id, owner=owner, start=body.start)
    except DuplicateTitleError as exc:
        raise HTTPException(status_code=409, detail=f"chapter_title_conflict: {exc}") from exc
    if renames is None:
        raise HTTPException(status_code=404, detail=f"document_not_found: {body.document_id}")
    response = mutation_response(session_context).model_dump()
    response["renames"] = renames
    return response


@router.get("/word-match")
def match_words(
    document: str,
    words: str,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, list[str]]:
    """The manuscript chapters of *document* containing *words*, for the chapter list's Word filter."""
    chapter_ids = svc.chapters_with_words(document, words, owner=owner)
    if chapter_ids is None:
        raise HTTPException(status_code=422, detail="words must not be blank")
    return {"chapter_ids": chapter_ids}


@router.get("/{chapter_id}")
def get_chapter(
    chapter_id: str,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    ch = svc.open(chapter_id, owner=owner)
    if ch is None:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return serialize_chapter(ch).model_dump()


@router.get("/{chapter_id}/document")
def get_chapter_document(
    chapter_id: str,
    readonly: bool = False,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    content = svc.open_document(chapter_id, owner=owner, readonly=readonly)
    if content is None:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return ChapterDocumentResponse(content=content).model_dump()


@router.get("/{chapter_id}/character")
def get_character_attributes(
    chapter_id: str,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    attributes = svc.character_attributes(chapter_id, owner=owner)
    if attributes is None:
        raise HTTPException(status_code=404, detail=f"character_not_found: {chapter_id}")
    return CharacterAttributesWire(**asdict(attributes)).model_dump()


@router.put("/{chapter_id}/character")
def put_character_attributes(
    chapter_id: str,
    body: CharacterAttributesWire,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, str]:
    """Replace who the character is, answering the chapter's canonical text."""
    result = svc.save_character_attributes(chapter_id, CharacterAttributes(**body.model_dump()), owner=owner)
    if result is None:
        raise HTTPException(status_code=404, detail=f"character_not_found: {chapter_id}")
    return {"content": result.content}


@router.post("/{chapter_id}/pov")
def set_pov(
    chapter_id: str,
    body: PovRequest,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    """Set, suggest, or clear the chapter's point-of-view character."""
    result = svc.set_pov(chapter_id, body.name, owner=owner)
    if result is None:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return PovResponse(**result).model_dump()


@router.post("/{chapter_id}/left")
def mark_chapter_left(
    chapter_id: str,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, bool]:
    """Say that the editor has stopped showing the chapter."""
    if not svc.mark_left(chapter_id, owner=owner):
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return {"ok": True}


@router.post("/{chapter_id}/analyse")
def analyse_chapter(
    chapter_id: str,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, bool]:
    """Judge every mention and speaker of the chapter afresh, answering once that is done."""
    try:
        complete = svc.analyse(chapter_id, owner=owner)
    except ChapterCategoryMismatchError as exc:
        raise HTTPException(status_code=409, detail="only a manuscript chapter can be analysed") from exc
    except ChapterAnalysisUnavailableError as exc:
        raise HTTPException(status_code=503, detail=f"the analysis cannot run: {exc}") from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="the analysis is still running on the server") from exc
    if complete is None:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return {"complete": complete}


@router.put("/{chapter_id}/document")
def put_chapter_document(
    chapter_id: str,
    body: ChapterDocumentRequest,
    svc: Any = Depends(get_ch_service),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    result = svc.save_document(chapter_id, body.content, owner=owner)
    if result is None:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    summary = result.summary
    return ChapterDocumentResponse(
        content=result.content,
        summary=ChapterImportSummaryWire(
            created=summary.created,
            changed=summary.changed,
            added=summary.added,
            deleted=summary.deleted,
            warnings=list(summary.warnings) if summary.warnings else [],
        ),
        warnings=list(summary.warnings) if summary.warnings else [],
    ).model_dump()


@router.post("/{chapter_id}/reorder")
def reorder_chapter(
    chapter_id: str,
    body: ReorderChapterRequest,
    svc: Any = Depends(get_ch_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    try:
        ch = svc.move(chapter_id=chapter_id, after_chapter_id=body.after_chapter_id, owner=owner)
    except ChapterAfterNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"after_chapter_not_found: {exc}") from exc
    except ChapterCategoryMismatchError as exc:
        raise HTTPException(status_code=409, detail=f"chapter_category_mismatch: {exc}") from exc
    if ch is None:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return mutation_response(session_context).model_dump()


@router.put("/{chapter_id}")
def update_chapter(
    chapter_id: str,
    body: UpdateChapterRequest,
    svc: Any = Depends(get_ch_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    try:
        ch = svc.update(chapter_id=chapter_id, title=body.attrs.title, owner=owner)
    except DuplicateTitleError as exc:
        raise HTTPException(status_code=409, detail=f"chapter_title_conflict: {exc}") from exc
    if ch is None:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return mutation_response(session_context).model_dump()


@router.delete("/{chapter_id}")
def delete_chapter(
    chapter_id: str,
    svc: Any = Depends(get_ch_service),
    session_context: SessionContext | None = Depends(get_session_context),
    owner: str = Depends(get_owner),
) -> dict[str, Any]:
    deleted = svc.delete(chapter_id, owner=owner)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"chapter_not_found: {chapter_id}")
    return mutation_response(session_context).model_dump()
