"""How many paragraphs each character is in, as README_word_frequency.md specifies."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from dockb.models.chapter import Chapter
from dockb.models.utterance import UtteranceRecord
from dockb.services.utterances import choose_speaker


@dataclass(frozen=True)
class CharacterPresence:
    """The number of manuscript paragraphs one character is in."""

    character_id: str
    title: str
    paragraphs: int
    mentioned: int
    speaks: int


def count_presence(
    characters: Sequence[Chapter],
    mentions: Mapping[str, Sequence[str]],
    utterances: Iterable[UtteranceRecord],
    paragraph_utterances: Mapping[str, Sequence[str]],
) -> list[CharacterPresence]:
    """One row for each of *characters*, the one in most paragraphs first.

    *mentions* maps a paragraph id to the characters it mentions, and
    *paragraph_utterances* maps every manuscript paragraph id to the utterances
    that run through it.
    """
    mentioned: dict[str, set[str]] = {character.id: set() for character in characters}
    speaks: dict[str, set[str]] = {character.id: set() for character in characters}
    speakers: dict[str, str] = {}
    for utterance in utterances:
        speaker = choose_speaker(utterance.edges).speaker
        if speaker is not None and speaker.character_id in speaks:
            speakers[utterance.id] = speaker.character_id
            if utterance.paragraph_id in paragraph_utterances:
                speaks[speaker.character_id].add(utterance.paragraph_id)
    for paragraph_id, utterance_ids in paragraph_utterances.items():
        for character_id in mentions.get(paragraph_id, ()):
            if character_id in mentioned:
                mentioned[character_id].add(paragraph_id)
        for utterance_id in utterance_ids:
            if utterance_id in speakers:
                speaks[speakers[utterance_id]].add(paragraph_id)
    rows = [
        CharacterPresence(
            character_id=character.id,
            title=character.title,
            paragraphs=len(mentioned[character.id] | speaks[character.id]),
            mentioned=len(mentioned[character.id]),
            speaks=len(speaks[character.id]),
        )
        for character in characters
    ]
    return sorted(rows, key=lambda row: (-row.paragraphs, row.title.lower()))
