"""Text offsets as the editor counts them.

JavaScript counts a character outside the Basic Multilingual Plane, such as an emoji, as two, and Python
counts it as one. An offset is converted wherever it passes between the server and the editor.
"""

from __future__ import annotations


def to_editor_offset(text: str, offset: int) -> int:
    """The editor's count of *offset*, which counts the characters of *text*."""
    return offset + sum(_is_counted_twice(character) for character in text[:offset])


def from_editor_offset(text: str, editor_offset: int) -> int:
    """The number of characters of *text* that start before *editor_offset*; inverts ``to_editor_offset``."""
    counted = 0
    for offset, character in enumerate(text):
        if counted >= editor_offset:
            return offset
        counted += 2 if _is_counted_twice(character) else 1
    return len(text)


def _is_counted_twice(character: str) -> bool:
    return character > "\uffff"
