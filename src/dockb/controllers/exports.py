"""Export routes: templates, contact details, and the exported files themselves."""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response

from dockb.controllers.auth import get_owner
from dockb.controllers.schemas.exports import (
    ContactBody,
    ExportRequest,
    HeadingResponse,
    HeadingsResponse,
    TemplateChoice,
    TemplatePreviewRequest,
    TemplateRequest,
    TemplateResponse,
    TemplatesResponse,
)
from dockb.exceptions import (
    DocumentNotFoundError,
    DuplicateTemplateNameError,
    ExportRefusedError,
    ReadOnlyTemplateError,
    TemplateNotFoundError,
    UnreadableChapterError,
)
from dockb.export.contact import ContactDetails
from dockb.services.export_service import ExportService
from dockb.services.export_templates import ExportTemplate, ExportTemplateService

router = APIRouter(prefix="/api", tags=["export"])

_WORD_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_template_service: ExportTemplateService | None = None
_export_service: ExportService | None = None


def set_export_template_service(service: ExportTemplateService | None) -> None:
    global _template_service  # noqa: PLW0603
    _template_service = service


def set_export_service(service: ExportService | None) -> None:
    global _export_service  # noqa: PLW0603
    _export_service = service


def get_export_template_service() -> ExportTemplateService:
    if _template_service is None:
        raise HTTPException(status_code=503, detail="export_service_unavailable")
    return _template_service


def get_export_service() -> ExportService:
    if _export_service is None:
        raise HTTPException(status_code=503, detail="export_service_unavailable")
    return _export_service


Templates = Annotated[ExportTemplateService, Depends(get_export_template_service)]
Exports = Annotated[ExportService, Depends(get_export_service)]
Owner = Annotated[str, Depends(get_owner)]


@contextmanager
def _errors_as_responses() -> Iterator[None]:
    try:
        yield
    except DocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"document_not_found: {exc}") from exc
    except TemplateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"template_not_found: {exc}") from exc
    except ReadOnlyTemplateError as exc:
        raise HTTPException(status_code=403, detail=f"template_read_only: {exc}") from exc
    except DuplicateTemplateNameError as exc:
        raise HTTPException(status_code=409, detail=f"duplicate_template_name: {exc}") from exc
    except ExportRefusedError as exc:
        raise HTTPException(status_code=422, detail=f"export_refused: {exc}") from exc
    except UnreadableChapterError as exc:
        raise HTTPException(status_code=422, detail=f"chapter_unreadable: {exc}") from exc


def _template_response(template: ExportTemplate) -> TemplateResponse:
    return TemplateResponse(id=template.id, name=template.name, read_only=template.read_only, settings=template.settings)


@router.get("/export/templates")
def list_templates(svc: Templates, owner: Owner, document_id: str | None = None) -> TemplatesResponse:
    with _errors_as_responses():
        last_used_id = None if document_id is None else svc.last_used_id(document_id, owner=owner)
        templates = [_template_response(template) for template in svc.list_templates(owner=owner)]
    return TemplatesResponse(templates=templates, last_used_id=last_used_id)


@router.post("/export/templates")
def create_template(body: TemplateRequest, svc: Templates, owner: Owner) -> TemplateResponse:
    with _errors_as_responses():
        return _template_response(svc.create(body.name, body.settings, owner=owner))


@router.put("/export/templates/{template_id}")
def replace_template(template_id: str, body: TemplateRequest, svc: Templates, owner: Owner) -> TemplateResponse:
    with _errors_as_responses():
        return _template_response(svc.replace(template_id, body.name, body.settings, owner=owner))


@router.delete("/export/templates/{template_id}", status_code=204)
def delete_template(template_id: str, svc: Templates, owner: Owner) -> None:
    with _errors_as_responses():
        svc.delete(template_id, owner=owner)


@router.get("/export/contact")
def get_contact(svc: Templates, owner: Owner) -> ContactBody:
    return ContactBody(**asdict(svc.get_contact(owner=owner)))


@router.put("/export/contact")
def put_contact(body: ContactBody, svc: Templates, owner: Owner) -> ContactBody:
    svc.set_contact(ContactDetails(**body.model_dump()), owner=owner)
    return body


@router.post("/documents/{document_id}/export/headings")
def list_headings(document_id: str, body: TemplateChoice, svc: Exports, owner: Owner) -> HeadingsResponse:
    with _errors_as_responses():
        headings = svc.headings(document_id, body.template_id, owner=owner)
    return HeadingsResponse(headings=[HeadingResponse(chapter_id=heading.chapter_id, lines=heading.lines) for heading in headings])


@router.post("/documents/{document_id}/export")
def export_document(document_id: str, body: ExportRequest, svc: Exports, owner: Owner) -> Response:
    with _errors_as_responses():
        file = svc.export(document_id, body.template_id, body.chapter_ids, owner=owner)
    disposition = f"attachment; filename*=UTF-8''{quote(file.name, safe='')}"
    return Response(file.content, media_type=_WORD_MEDIA_TYPE, headers={"Content-Disposition": disposition})


@router.put("/documents/{document_id}/export/last-template", status_code=204)
def put_last_template(document_id: str, body: TemplateChoice, svc: Templates, owner: Owner) -> None:
    with _errors_as_responses():
        svc.remember_last_used(document_id, body.template_id, owner=owner)


@router.post("/documents/{document_id}/export/template-preview")
def preview_template(document_id: str, body: TemplatePreviewRequest, svc: Exports, owner: Owner) -> Response:
    with _errors_as_responses():
        if body.chapter_id is None:
            content = svc.preview_title_page(document_id, body.settings, owner=owner)
        else:
            content = svc.preview_chapter(document_id, body.settings, body.chapter_id, owner=owner)
    return Response(content, media_type=_WORD_MEDIA_TYPE)
