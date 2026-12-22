"""Chapter model for document hierarchy."""

from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import Field

from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import SceneBreak
from dockb.models.utils.dockb_collection import DockbCollection, DockbModelBase, InsertionMode

from .base import DockbModel

Gender = Literal["male", "female"]


def name_entries(chapter: Chapter) -> list[str]:
    """Names that can identify a character, ordered by matching precedence."""
    entries = [
        *(chapter.nicknames or []),
        chapter.first_name,
        chapter.surname,
        " ".join([chapter.first_name, *chapter.middle_names, chapter.surname]).strip(),
    ]
    seen: list[str] = []
    for entry in entries:
        entry = entry.strip()
        if entry and entry.casefold() not in [seen_entry.casefold() for seen_entry in seen]:
            seen.append(entry)
    return seen


def name_words(value: str) -> list[str]:
    """A name's lowercase word list, with hyphens treated as separators."""
    return [word for word in value.casefold().replace("-", " ").split() if word]


def folded_name_words(value: str) -> list[str]:
    """A name's :func:`name_words` with accents dropped, so a typed "jon" finds "Jón"."""
    decomposed = unicodedata.normalize("NFKD", value)
    return name_words("".join(char for char in decomposed if not unicodedata.combining(char)))


class Chapter(DockbModel):
    """A chapter containing a list of paragraphs.

    ``category`` is ``Chapter`` (the manuscript, the default) or ``Character``
    (supporting material). A ``Character`` chapter is never published.
    """

    title: str = ""
    act: str = ""
    category: Literal["Chapter", "Character"] = "Chapter"
    # Character-chapter properties (hand-maintained in the file's front matter,
    # meaningful only for category "Character"): who this character is, for POV
    # matching. Empty/None on manuscript chapters.
    first_name: str = ""
    surname: str = ""
    middle_names: list[str] = Field(default_factory=list)
    nicknames: list[str] = Field(default_factory=list)
    age: int | None = None
    location: str = ""
    gender: Gender | None = None
    # The id of the Character chapter this chapter is written from ("" = no POV).
    pov: str = ""
    paragraphs: DockbCollection[Paragraph] = Field(default_factory=DockbCollection)
    scene_breaks: list[SceneBreak] = Field(default_factory=list)

    def get_text(self) -> str:
        if self.dirty:
            return self.text
        if not self.paragraphs:
            return self.text
        return "".join(paragraph.get_text() for paragraph in self.paragraphs)

    def clear_semantics(self) -> None:
        for paragraph in self.paragraphs:
            paragraph.clear_semantics()
        self.paragraphs.clear()

    def delete_child(self, child_id: str) -> bool:
        if self.paragraphs.delete(child_id):
            return True
        for paragraph in self.paragraphs:
            if paragraph.delete_child(child_id):
                return True
        return False

    def insert_child(self, child: DockbModelBase, insertion_mode: InsertionMode, after: str | None = None) -> None:
        if not isinstance(child, Paragraph):
            raise TypeError(f"Expected Paragraph, got {type(child).__name__}")
        self.paragraphs.insert(child, insertion_mode, after)
