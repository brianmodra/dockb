"""The inline formatting of a token as the token queries return it."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from dockb.models.formatting import Family, Weight, style_and_decoration


def token_formatting(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return a record's ``token_*`` formatting columns as ``Token`` keyword arguments."""
    style, decoration = style_and_decoration(record.get("token_style") or "", record.get("token_decoration") or "")
    return {
        "style": style,
        "weight": Weight(record.get("token_weight") or ""),
        "family": Family(record.get("token_family") or ""),
        "size": record.get("token_size") or "",
        "decoration": decoration,
    }
