"""Schemas for exporting a manuscript, and for export templates and contact details."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from dockb.export.template_settings import TemplateSettings, single_line

TemplateName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(single_line)]
ContactLine = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200), AfterValidator(single_line)]


class TemplateRequest(BaseModel):
    """A template to create, or to put in place of one."""

    name: TemplateName
    settings: TemplateSettings


class TemplateResponse(BaseModel):
    """A template the account can export with."""

    id: str
    name: str
    read_only: bool
    settings: TemplateSettings


class TemplatesResponse(BaseModel):
    """The account's templates; *last_used_id* is None unless the request named a document."""

    templates: list[TemplateResponse]
    last_used_id: str | None = None


class ContactBody(BaseModel):
    """The writer's contact details, in both directions."""

    legal_name: ContactLine = ""
    address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    email: ContactLine = ""
    phone: ContactLine = ""


class TemplateChoice(BaseModel):
    """The template to use."""

    template_id: str


class HeadingResponse(BaseModel):
    """The one or two lines that head a chapter."""

    chapter_id: str
    lines: list[str]


class HeadingsResponse(BaseModel):
    """The heading of every chapter that can be exported, in document order."""

    headings: list[HeadingResponse]


class ExportRequest(BaseModel):
    """What to export. *chapter_ids* must be given, so that leaving it out cannot export the whole document by mistake."""

    template_id: str
    format: Literal["docx"]
    chapter_ids: list[str] | None = Field(description="The chapters to export, or null for the whole document")


class TemplatePreviewRequest(BaseModel):
    """Unsaved template settings, and what to show with them."""

    settings: TemplateSettings
    chapter_id: str | None = Field(description="The chapter to show, or null for the title page")
