"""Tests for the scene-break lines of chapter markdown."""

from __future__ import annotations

import pytest

from dockb.infrastructure.markdown import scene_breaks
from dockb.infrastructure.markdown.scene_breaks import Marker, TextPiece
from dockb.models.formatting import FormatRun, Style


def test_a_break_is_written_as_a_rule_with_its_id() -> None:
    assert scene_breaks.render("s-1") == '<hr data-scene-id="s-1">'


def test_the_written_line_is_read_back_with_its_id() -> None:
    assert scene_breaks.read_marker(scene_breaks.render("s-1")) == Marker("s-1")


@pytest.mark.parametrize("line", ["---", "***", "___", "* * *", "----", "-----", "____", "- - -", "  ---  ", "<hr>"])
def test_a_typed_rule_is_a_break_without_an_id(line: str) -> None:
    assert scene_breaks.read_marker(line) == Marker(None)


@pytest.mark.parametrize("line", ["--", "**", "- - x", "--- and more", "**bold**", "", "Text.", "-*-", "<hr> text"])
def test_anything_else_is_text(line: str) -> None:
    assert scene_breaks.read_marker(line) is None


def test_text_is_cut_at_each_break_line_with_its_formatting() -> None:
    text = "One.\n---\nTwo.\n* * *\nThree."
    italic_two = FormatRun(9, 13, Style.ITALIC)

    pieces = scene_breaks.split_at_markers(text, [italic_two])

    assert pieces == [
        TextPiece("One.", []),
        Marker(None),
        TextPiece("Two.", [FormatRun(0, 4, Style.ITALIC)]),
        Marker(None),
        TextPiece("Three.", []),
    ]


def test_text_without_a_break_line_is_one_piece() -> None:
    runs = [FormatRun(0, 3, Style.ITALIC)]
    assert scene_breaks.split_at_markers("One.\nTwo---three.", runs) == [TextPiece("One.\nTwo---three.", runs)]
