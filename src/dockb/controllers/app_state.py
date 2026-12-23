"""Per-user app-state routes: GET and PUT /api/app/state.

State is keyed to the authenticated user from the session cookie and stored in
the SQLite ``app_state`` table; ``panel_widths`` is transported as a JSON
object and serialized to the TEXT column. See ``README_auth.md`` §6 step 5 and
``README_markdown_editor_ui.md`` §9.
"""

# pylint: disable=invalid-name,missing-function-docstring

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, cast

from fastapi import APIRouter, Depends

from dockb.controllers.auth import get_auth_service, get_current_user
from dockb.controllers.schemas.app_state import AppStateRequest, AppStateResponse, EditorFont
from dockb.dialogue_quotes import DialogueQuotes

router = APIRouter(prefix="/api/app", tags=["app-state"])

_JSON_FIELDS = {"panel_widths", "chapter_list_fields", "raw_markdown_enabled"}
_AFTER_HOURS_FIELDS = {"after_hours_start", "time_zone"}


def _no_listener() -> None:
    return None


_after_hours_changed: Callable[[], None] = _no_listener


def set_after_hours_listener(listener: Callable[[], None]) -> None:
    """Have *listener* called whenever a writer's after hours change, so waiting work is judged afresh."""
    global _after_hours_changed  # noqa: PLW0603  # pylint: disable=global-statement
    _after_hours_changed = listener


def _to_response(row: dict[str, object] | None) -> AppStateResponse:
    if row is None:
        return AppStateResponse()
    return AppStateResponse(
        last_document_id=cast(str | None, row.get("last_document_id")),
        panel_widths=_decoded(row.get("panel_widths")),
        edit_mode=cast(str | None, row.get("edit_mode")),
        chapter_list_fields=_decoded(row.get("chapter_list_fields")),
        raw_markdown_enabled=_decoded(row.get("raw_markdown_enabled")),
        after_hours_start=cast(str | None, row.get("after_hours_start")),
        time_zone=cast(str | None, row.get("time_zone")),
        editor_font=cast(EditorFont | None, row.get("editor_font")),
        editor_font_size=cast(int | None, row.get("editor_font_size")),
        dialogue_quotes=cast(DialogueQuotes | None, row.get("dialogue_quotes")),
    )


def _decoded(raw: object) -> Any:
    """A JSON-valued column's value, or None when it is unset or unreadable."""
    if raw is None:
        return None
    try:
        return json.loads(str(raw))
    except json.JSONDecodeError:
        return None


@router.get("/state")
def get_app_state(
    user_id: str = Depends(get_current_user),
    svc: Any = Depends(get_auth_service),
) -> AppStateResponse:
    return _to_response(svc.get_app_state(user_id))


@router.put("/state")
def put_app_state(
    body: AppStateRequest,
    user_id: str = Depends(get_current_user),
    svc: Any = Depends(get_auth_service),
) -> AppStateResponse:
    svc.set_app_state(user_id, _stored_fields(body))
    if body.model_fields_set & _AFTER_HOURS_FIELDS:
        _after_hours_changed()
    return _to_response(svc.get_app_state(user_id))


def _stored_fields(body: AppStateRequest) -> dict[str, object]:
    """The fields the request carries, as the store keeps them; the JSON-valued ones become text."""
    stored: dict[str, object] = {}
    for field in body.model_fields_set:
        value = getattr(body, field)
        stored[field] = json.dumps(value) if field in _JSON_FIELDS and value is not None else value
    return stored
