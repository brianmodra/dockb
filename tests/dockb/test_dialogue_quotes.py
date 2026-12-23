"""Tests for the kind of quote a document uses, and the kind an account's new documents start with."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from dockb.dialogue_quotes import AccountDialogueQuotes, stored_dialogue_quotes


@pytest.mark.parametrize(
    ("value", "default", "expected"),
    [
        ("single", "double", "single"),
        ("double", "single", "double"),
        (None, "single", "single"),
        ("other", "single", "single"),
        (None, "double", "double"),
    ],
)
def test_a_missing_or_unknown_stored_kind_reads_as_the_default(value, default, expected) -> None:
    assert stored_dialogue_quotes(value, default) == expected


@pytest.mark.parametrize(
    ("user", "state", "expected"),
    [
        ({"username": "abby"}, {"dialogue_quotes": "single"}, "single"),
        ({"username": "abby"}, {"dialogue_quotes": None}, "double"),
        ({"username": "abby"}, None, "double"),
        (None, {"dialogue_quotes": "single"}, "double"),
    ],
)
def test_an_accounts_new_documents_use_double_quotes_until_it_chooses(user, state, expected) -> None:
    store = MagicMock()
    store.get_user_by_id.return_value = user
    store.get_app_state.return_value = state

    assert AccountDialogueQuotes(store)("acct-1") == expected

    store.get_user_by_id.assert_called_once_with("acct-1")
    if user is not None:
        store.get_app_state.assert_called_once_with("abby")
