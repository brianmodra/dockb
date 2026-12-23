"""A writer's export templates and contact details."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

from dockb.exceptions import DocumentNotFoundError, DuplicateTemplateNameError, ReadOnlyTemplateError, TemplateNotFoundError
from dockb.export.contact import ContactDetails
from dockb.export.template_settings import STANDARD_MANUSCRIPT, TemplateSettings
from dockb.infrastructure.accounts.exports import StoredTemplate

if TYPE_CHECKING:
    from dockb.infrastructure.accounts.store import AccountStore
    from dockb.repositories.document_repository import DocumentRepository


@dataclass(frozen=True)
class ExportTemplate:
    """A named template; the one DockB supplies is *read_only*."""

    id: str
    name: str
    settings: TemplateSettings
    read_only: bool = False


BUILT_IN_TEMPLATE = ExportTemplate("standard", "Standard manuscript", STANDARD_MANUSCRIPT, read_only=True)


class ExportTemplateService:
    """Keeps templates and contact details for each account, and answers with the built-in template beside its own."""

    def __init__(self, account_store: AccountStore, document_repo: DocumentRepository) -> None:
        self._account_store = account_store
        self._document_repo = document_repo

    def list_templates(self, *, owner: str) -> list[ExportTemplate]:
        """Every template the account can use, the built-in one first."""
        return [BUILT_IN_TEMPLATE, *(_loaded(stored) for stored in self._account_store.list_export_templates(owner))]

    def get(self, template_id: str, *, owner: str) -> ExportTemplate:
        """One template; raises TemplateNotFoundError when the account cannot use one with that id."""
        if template_id == BUILT_IN_TEMPLATE.id:
            return BUILT_IN_TEMPLATE
        stored = self._account_store.get_export_template(owner, template_id)
        if stored is None:
            raise TemplateNotFoundError(template_id)
        return _loaded(stored)

    def create(self, name: str, settings: TemplateSettings, *, owner: str) -> ExportTemplate:
        """Keep a new template; raises DuplicateTemplateNameError when the name is taken."""
        template = ExportTemplate(str(uuid4()), name, settings)
        self._account_store.add_export_template(owner, _stored(template))
        return template

    def replace(self, template_id: str, name: str, settings: TemplateSettings, *, owner: str) -> ExportTemplate:
        """Rename and change a template."""
        _refuse_built_in(template_id)
        template = ExportTemplate(template_id, name, settings)
        if not self._account_store.replace_export_template(owner, _stored(template)):
            raise TemplateNotFoundError(template_id)
        return template

    def delete(self, template_id: str, *, owner: str) -> None:
        """Remove a template."""
        _refuse_built_in(template_id)
        if not self._account_store.delete_export_template(owner, template_id):
            raise TemplateNotFoundError(template_id)

    def last_used_id(self, document_id: str, *, owner: str) -> str:
        """The id of the template the document was last exported with, or of the built-in one when that is unknown."""
        self._require_document(document_id, owner)
        return self._account_store.get_last_export_template(owner, document_id) or BUILT_IN_TEMPLATE.id

    def remember_last_used(self, document_id: str, template_id: str, *, owner: str) -> None:
        """Record the template the document was exported with. No record stands for the built-in one."""
        self._require_document(document_id, owner)
        template = self.get(template_id, owner=owner)
        if template.read_only:
            self._account_store.forget_last_export_template(document_id)
        else:
            self._account_store.set_last_export_template(owner, document_id, template.id)

    def get_contact(self, *, owner: str) -> ContactDetails:
        """The account's contact details."""
        return self._account_store.get_contact_details(owner)

    def set_contact(self, contact: ContactDetails, *, owner: str) -> None:
        """Replace the account's contact details."""
        self._account_store.set_contact_details(owner, contact)

    def byline(self, author: str, *, owner: str) -> str:
        """The name a book by *author* is published under.

        An imported document may have its account's username as its author, and
        nobody publishes under that, so the legal name stands in for it.
        """
        user = self._account_store.get_user_by_id(owner)
        is_chosen_name = author.strip() not in ("", user["username"] if user is not None else "")
        return author if is_chosen_name else self.get_contact(owner=owner).legal_name.strip() or author

    def _require_document(self, document_id: str, owner: str) -> None:
        if self._document_repo.load_shell(document_id, owner) is None:
            raise DocumentNotFoundError(document_id)


def _refuse_built_in(template_id: str) -> None:
    if template_id == BUILT_IN_TEMPLATE.id:
        raise ReadOnlyTemplateError(template_id)


def _loaded(stored: StoredTemplate) -> ExportTemplate:
    return ExportTemplate(stored.id, stored.name, TemplateSettings.model_validate_json(stored.settings))


def _stored(template: ExportTemplate) -> StoredTemplate:
    if template.name.casefold() == BUILT_IN_TEMPLATE.name.casefold():
        raise DuplicateTemplateNameError(template.name)
    return StoredTemplate(template.id, template.name, template.settings.model_dump_json())
