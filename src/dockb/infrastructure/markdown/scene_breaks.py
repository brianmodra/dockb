"""Scene breaks in chapter markdown: how one is written, and which lines are read as one."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

from dockb.models.formatting import FormatRun, slice_runs

SCENE_ID_ATTR = "data-scene-id"

# The rules a writer types for a scene break: three or more of one of the characters, spaces allowed between them.
_TYPED_RULE = re.compile(r"(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}")
_RULE_TAG = re.compile(r"<hr\b([^>]*)>", re.IGNORECASE)
_SCENE_ID = re.compile(rf'\b{SCENE_ID_ATTR}="([^"]*)"')


@dataclass(frozen=True)
class Marker:
    """A line read as a scene break; *scene_id* is None when the line carries no id of its own."""

    scene_id: str | None


@dataclass(frozen=True)
class TextPiece:
    """Paragraph text between scene-break lines, with its formatting runs."""

    text: str
    runs: list[FormatRun]


def render(scene_id: str) -> str:
    """The line a scene break is written as."""
    return f'<hr {SCENE_ID_ATTR}="{html.escape(scene_id)}">'


def read_marker(line: str) -> Marker | None:
    """The scene break *line* stands for, or None when it is text."""
    stripped = line.strip()
    if _TYPED_RULE.fullmatch(stripped):
        return Marker(None)
    tag = _RULE_TAG.fullmatch(stripped)
    if tag is None:
        return None
    scene_id = _SCENE_ID.search(tag.group(1))
    return Marker(html.unescape(scene_id.group(1)) if scene_id and scene_id.group(1) else None)


def split_at_markers(text: str, runs: list[FormatRun]) -> list[TextPiece | Marker]:
    """*text* cut at each line that is a scene break, in order.

    The newlines around a break line go with it. Pieces may be empty; the caller decides what an empty one means.
    """
    pieces: list[TextPiece | Marker] = []
    piece_start = 0
    line_start = 0
    for line in text.split("\n"):
        line_end = line_start + len(line)
        marker = read_marker(line)
        if marker is not None:
            piece_end = max(piece_start, line_start - 1)
            pieces.append(TextPiece(text[piece_start:piece_end], slice_runs(runs, piece_start, piece_end)))
            pieces.append(marker)
            piece_start = line_end + 1
        line_start = line_end + 1
    if not pieces:
        return [TextPiece(text, runs)]
    end = len(text)
    pieces.append(TextPiece(text[min(piece_start, end) :], slice_runs(runs, piece_start, end)))
    return pieces
