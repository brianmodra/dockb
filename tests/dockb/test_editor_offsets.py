"""Tests for converting text offsets to and from the editor's count."""

from __future__ import annotations

import pytest

from dockb.editor_offsets import from_editor_offset, to_editor_offset

_TEXT = "a\U0001f600b\u2019\U0001f600c"


@pytest.mark.parametrize(("offset", "editor_offset"), [(0, 0), (1, 1), (2, 3), (3, 4), (4, 5), (5, 7), (6, 8)])
def test_an_emoji_counts_as_two_in_the_editor(offset: int, editor_offset: int) -> None:
    assert to_editor_offset(_TEXT, offset) == editor_offset
    assert from_editor_offset(_TEXT, editor_offset) == offset


def test_an_offset_past_the_text_ends_it() -> None:
    assert from_editor_offset(_TEXT, 99) == len(_TEXT)
