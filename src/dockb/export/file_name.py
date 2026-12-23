"""The name an exported file is saved under."""

from __future__ import annotations

import re
from collections.abc import Sequence

_NOT_IN_FILE_NAMES = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# File systems hold 255 bytes; these leave room for the extension and for the "(1)" a browser adds.
_LONGEST_TITLE_BYTES = 140
_LONGEST_HEADING_BYTES = 80


def export_file_name(document_title: str, chosen_headings: Sequence[Sequence[str]] | None, extension: str) -> str:
    """The name for a file of the whole document, when *chosen_headings* is None, or of the chapters with those heading lines."""
    title = _file_safe(document_title, _LONGEST_TITLE_BYTES) or "Manuscript"
    if chosen_headings is None:
        return f"{title}.{extension}"
    chapters = "chapters"
    if len(chosen_headings) == 1:
        chapters = _file_safe(" ".join(chosen_headings[0]), _LONGEST_HEADING_BYTES) or "chapter"
    return f"{title} - {chapters}.{extension}"


def _file_safe(text: str, longest_bytes: int) -> str:
    words = " ".join(_NOT_IN_FILE_NAMES.sub(" ", text).split())
    return words.encode("utf-8")[:longest_bytes].decode("utf-8", errors="ignore").strip(" .")
