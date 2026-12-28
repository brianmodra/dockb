"""The items of the MCP tools that say who is mentioned and who speaks (``infrastructure/mcp/README_tools.md``).

Each function takes *titles*, the title of every character chapter of the
document by id, and names a character only from it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from dockb.models.utterance import PlacedUtterance
from dockb.services.mcp_answers import chapter_reference, character_reference, paragraph_reference
from dockb.services.utterances import choose_speaker

# Far enough under the cap of an answer that a quote with every character escaped still fits.
MAX_QUOTE_CHARS = 10_000

# The states of ``README_mentions.md`` in which the stored verdicts are up to date.
_CHECKED_STATES = (2, 3)


def mention_items(
    chapter: Mapping[str, Any], states: Iterable[Mapping[str, Any]], titles: Mapping[str, str]
) -> list[dict[str, Any]]:
    """One item for each paragraph of *chapter*, from its ``MentionsRepository.paragraph_states``."""
    return [
        {
            "chapter": chapter_reference(chapter["id"], chapter["title"], chapter["index"]),
            "paragraph": paragraph_reference(state["id"], state["index"]),
            "mentions": [character_reference(character, titles[character]) for character in state["mentions"] if character in titles],
            "checked": state["state"] in _CHECKED_STATES,
        }
        for state in sorted(states, key=lambda state: state["index"])
    ]


def quotes_spoken_by(character_id: str, quotes: Sequence[PlacedUtterance]) -> list[PlacedUtterance]:
    """The *quotes* whose chosen speaker is the character."""
    speakers = ((quote, choose_speaker(quote.record.edges).speaker) for quote in quotes)
    return [quote for quote, speaker in speakers if speaker is not None and speaker.character_id == character_id]


def quote_item(quote: PlacedUtterance, titles: Mapping[str, str]) -> dict[str, Any]:
    """One quote with its chosen speaker and the verdict that chose them."""
    record = quote.record
    verdict = choose_speaker(record.edges).speaker
    text: dict[str, Any] = {"id": record.id, "text": record.text[:MAX_QUOTE_CHARS]}
    if len(record.text) > MAX_QUOTE_CHARS:
        text["text_omitted"] = len(record.text) - MAX_QUOTE_CHARS
    speaker = None
    if verdict is not None and verdict.character_id in titles:
        speaker = character_reference(verdict.character_id, titles[verdict.character_id])
    return {
        "chapter": chapter_reference(quote.chapter_id, quote.chapter_title, quote.chapter_index),
        "paragraph": paragraph_reference(record.paragraph_id, quote.paragraph_index),
        "quote": text,
        "speaker": speaker,
        "confidence": verdict.confidence if verdict is not None else None,
        "method": verdict.method if verdict is not None else None,
    }
