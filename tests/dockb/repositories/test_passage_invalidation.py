"""Tests for the hash that decides whether an indexed paragraph is still current."""

from dockb.repositories.passage_invalidation import BLANK_TEXT_HASH, passage_text_hash


def test_spacing_does_not_change_the_hash() -> None:
    assert passage_text_hash("Oke returned. He sat.") == passage_text_hash(" Oke  returned.\nHe sat.\n")


def test_a_changed_word_changes_the_hash() -> None:
    assert passage_text_hash("Oke returned.") != passage_text_hash("Oke departed.")


def test_whitespace_alone_is_blank() -> None:
    assert passage_text_hash(" \n") == BLANK_TEXT_HASH
