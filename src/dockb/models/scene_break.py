"""A scene break: the separator between two paragraphs of a chapter, where one scene ends and the next begins."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict


class SceneBreak(BaseModel):
    """A scene break, placed before the paragraph that opens the next scene.

    A scene starts at its break, so a scene's own attributes belong on the break that opens it.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    before_paragraph_id: str


def scene_breaks_from_pairs(pairs: Iterable[Sequence[str]] | None) -> list[SceneBreak]:
    """Scene breaks from ``[break id, id of the paragraph it stands before]`` pairs, as the graph reads them."""
    return [SceneBreak(id=str(scene_id), before_paragraph_id=str(before)) for scene_id, before in pairs or []]
