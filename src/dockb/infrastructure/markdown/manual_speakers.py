"""The ``data-speakers`` attribute: a paragraph's manual speaker corrections, as written.

The attribute is source data, unlike the derived ``data-mentions``: readers keep
each entry exactly as written, and writers write the entries back unchanged.
What an entry means is specified in ``services/README_utterances.md``.
"""

from __future__ import annotations

import html
from collections.abc import Sequence

SPEAKERS_ATTR = "data-speakers"


def parse_speakers_attr(value: str | None) -> list[str]:
    """The entries of a ``data-speakers`` value, already HTML-unescaped, with blank entries dropped."""
    if not value:
        return []
    return [entry.strip() for entry in value.split(",") if entry.strip()]


def render_speakers_attr(entries: Sequence[str]) -> str:
    """The ``data-speakers`` span attribute for *entries*, or nothing when there are none."""
    if not entries:
        return ""
    return f' {SPEAKERS_ATTR}="{html.escape(",".join(entries), quote=True)}"'
