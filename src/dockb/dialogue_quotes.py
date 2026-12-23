"""The kinds of quotation mark a document can put its dialogue in."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal, Protocol, cast, get_args

DialogueQuotes = Literal["double", "single"]

DEFAULT_DIALOGUE_QUOTES: DialogueQuotes = "double"

NewDocumentQuotes = Callable[[str], DialogueQuotes]
"""Answers the kind of quote the new documents of an account id start with."""


def stored_dialogue_quotes(value: object, default: DialogueQuotes = DEFAULT_DIALOGUE_QUOTES) -> DialogueQuotes:
    """The kind that a stored *value* stands for, where a missing or unknown one is *default*."""
    return cast(DialogueQuotes, value) if value in get_args(DialogueQuotes) else default


def default_new_document_quotes(_owner: str) -> DialogueQuotes:
    """The kind every account's new documents use when no account store is configured."""
    return DEFAULT_DIALOGUE_QUOTES


class AccountStateStore(Protocol):
    """The account store's view an account's choice is read from."""

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        """The user row with internal id *user_id*, or None."""

    def get_app_state(self, username: str) -> dict[str, Any] | None:
        """The username's app-state row, or None."""


class AccountDialogueQuotes:  # pylint: disable=too-few-public-methods
    """Read the kind of quote an account chose for its new documents, by account id."""

    def __init__(self, store: AccountStateStore) -> None:
        self._store = store

    def __call__(self, owner: str) -> DialogueQuotes:
        user = self._store.get_user_by_id(owner)
        state = self._store.get_app_state(user["username"]) if user is not None else None
        return stored_dialogue_quotes(state.get("dialogue_quotes") if state is not None else None)
