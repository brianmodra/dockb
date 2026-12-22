"""A scene break: the separator between two paragraphs of a chapter, where one scene ends and the next begins."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class SceneBreak(BaseModel):
    """A scene break, placed before the paragraph that opens the next scene.

    A scene starts at its break, so a scene's own attributes belong on the break that opens it.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    before_paragraph_id: str
