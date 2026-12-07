"""Stored utterances and their speaker verdicts, as the graph returns them.

The design is specified in ``services/README_utterances.md``.
"""

from __future__ import annotations

from dataclasses import dataclass

UNRESOLVED_CHARACTER_ID = "unresolved"


@dataclass(frozen=True)
class SpeakerEdge:  # pylint: disable=too-many-instance-attributes
    """One ``SPOKEN_BY`` verdict on an utterance, as read from the graph."""

    character_id: str
    title: str | None
    method: str
    confidence: float
    reference: str = ""
    text_changed: bool = False
    overrides_manual: bool = False
    reason: str = ""

    @property
    def says_not_dialogue(self) -> bool:
        """Whether this is the writer's decision that nobody says the quote."""
        return self.method == "manual" and self.character_id == UNRESOLVED_CHARACTER_ID


@dataclass(frozen=True)
class UtteranceRecord:
    """A stored utterance and its verdicts."""

    id: str
    paragraph_id: str
    ordinal: int
    text: str
    text_hash: str
    edges: tuple[SpeakerEdge, ...]
