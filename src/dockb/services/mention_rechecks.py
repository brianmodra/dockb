"""What a character's changed names or gender sends back for evaluation, and what that evaluation keeps."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from dockb.models.chapter import Chapter, name_entries, name_words


def mark_character_mentions_outdated(  # pylint: disable=too-many-arguments
    document_id: str,
    character_id: str,
    names: Sequence[str],
    *,
    gender_changed: bool,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
) -> None:
    """Send back for evaluation the paragraphs that a character's changed names or gender could affect.

    *names* are the character's names before and after the change. A paragraph
    containing one loses its verdicts on the character and on everyone who
    shares a word of that name, because the change can move the name from one
    of them to another.
    """
    cast_words = {
        character.id: {word for entry in name_entries(character) for word in name_words(entry)}
        for character in chapter_repo.list_characters(document_id, owner)
    }
    distinct_names = dict.fromkeys(tuple(name_words(name)) for name in names)
    mentions_repo.mark_names_stale(
        document_id,
        names=[
            {
                "words": list(words),
                "character_ids": sorted({character_id, *(other for other, other_words in cast_words.items() if other_words & set(words))}),
            }
            for words in distinct_names
            if words
        ],
        pronouns=gender_changed,
        owner=owner,
    )


def kept_model_verdicts(
    stored: Sequence[dict[str, Any]], verdicts: list[dict[str, Any]], waiting: Sequence[Chapter]
) -> list[dict[str, Any]]:
    """The model's still valid verdicts on characters this evaluation says nothing about.

    A changed name outdates only the verdicts on the characters it could name,
    and this evaluation cannot find the others again: the model inferred them
    from the context.
    """
    decided = {verdict["character_id"] for verdict in verdicts} | {character.id for character in waiting}
    return [verdict for verdict in stored if verdict["method"] == "model" and verdict["character_id"] not in decided]
