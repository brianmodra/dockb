"""Related paragraphs route — GET /api/documents/{document_id}/related-paragraphs.

The editor lists its answer beside the text as the cursor moves. It reads the stored index and starts no paid call.
"""

# pylint: disable=invalid-name,global-statement

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from dockb.controllers.auth import get_current_user, get_owner
from dockb.services.passage_search import BookNotIndexedError, RelatedParagraphs

router = APIRouter(prefix="/api/documents", tags=["related-paragraphs"])

_passage_search: Any = None


def get_passage_search() -> Any:
    """The search that the application was composed with."""
    return _passage_search


def set_passage_search(search: Any) -> None:
    """Give the route its search."""
    global _passage_search  # noqa: PLW0603
    _passage_search = search


@router.get("/{document_id}/related-paragraphs")
def related_paragraphs(
    document_id: str,
    chapter_id: str,
    paragraph_id: str,
    search: Any = Depends(get_passage_search),
    owner: str = Depends(get_owner),
    _user: str = Depends(get_current_user),
) -> dict[str, Any]:
    """The paragraphs of other chapters about the same thing as one paragraph."""
    if search is None:
        raise HTTPException(status_code=503, detail="passage_search_unavailable")
    try:
        found = search.find_related_paragraphs(document_id, chapter_id, paragraph_id, owner=owner)
    except BookNotIndexedError:
        return {"indexed": False, **asdict(RelatedParagraphs([], []))}
    return {"indexed": True, **asdict(found)}
