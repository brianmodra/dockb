"""Asks the model whom each "he" and "she" of a chapter refers to.

It is a question of its own, put before the question about mentions and speakers, because one
answer holding both kept losing the speakers of quotes that name nobody.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from dockb.models.chapter import Chapter, Gender
from dockb.models.sentence import Sentence
from dockb.services.speakers import pronoun_gender

OTHER = "other"

PRONOUN_PROMPT = """You resolve pronouns in one chapter of a novel.

The input is JSON with:
- `characters`: the known characters by ID, with their names, nicknames, gender, and sometimes role and occupation.
- `paragraphs`: the chapter's paragraphs in order. In `text`, each third-person singular pronoun to resolve is
  followed by its number in braces: the paragraph's number, a dot, and its place in the paragraph, as in
  "She{4.1} waved to him{4.2}". The numbers are not part of the text.
- `judge`: the paragraph IDs to answer for. The other paragraphs are context only.

For every numbered pronoun in the paragraphs listed in `judge`, say which person it refers to:
- the character ID, when it is a known character;
- "other", when it is a person or thing with no entry in `characters`;
- "unsure", when the text does not settle it.

The list of characters is not complete. Guards, drivers, waiters and other people without an entry also appear, and
"he" or "she" often means one of them. When the text brings in a person who has no entry, such as "one of the men" or
"the doctor", the pronouns that follow can mean that person until the text turns to someone else. Never choose a
character merely because the gender fits or because they were in the scene earlier.

Read the whole chapter. Consider who acts and who is acted on, who is speaking, whose point of view the paragraph is
told from, and what makes sense in the scene; the nearest name is often not the answer. Inside quotation marks, a
pronoun usually means someone other than the speaker and the person spoken to. People also talk about a known
character who is not in the scene, or who was brought up several paragraphs earlier, by name or as "her fiancé" or
"your boss"; work out who that is before answering "other".

Return JSON only, with every numbered pronoun of the judged paragraphs exactly once, in reading order:
{"pronouns": {"4.1": "C3", "4.2": "other"}}
"""


@dataclass(frozen=True)
class Pronoun:
    """One "he" or "she" word of a chapter, and the number the question gives it."""

    number: str
    paragraph_id: str
    token_id: str
    gender: Gender


def list_pronouns(chapter: Chapter) -> list[Pronoun]:
    """Every "he" and "she" word of *chapter*, in reading order."""
    pronouns: list[Pronoun] = []
    for paragraph_number, paragraph in enumerate(chapter.paragraphs, start=1):
        place = 0
        for sentence in paragraph.sentences:
            for token in sentence.tokens:
                gender = pronoun_gender(token.text)
                if gender is not None:
                    place += 1
                    pronouns.append(Pronoun(f"{paragraph_number}.{place}", str(paragraph.id), str(token.id), gender))
    return pronouns


def marked_texts(chapter: Chapter, marks: Mapping[str, str]) -> dict[str, str]:
    """Each paragraph's text by id, with the mark of a token id, when it has one, in braces after its word."""
    return {
        str(paragraph.id): " ".join(_marked_sentence(sentence, marks).rstrip() for sentence in paragraph.sentences)
        for paragraph in chapter.paragraphs
    }


def _marked_sentence(sentence: Sentence, marks: Mapping[str, str]) -> str:
    if not sentence.tokens:
        return sentence.get_text()
    return "".join(
        f"{token.text}{{{marks[str(token.id)]}}}{token.trailing_ws}" if str(token.id) in marks else token.text + token.trailing_ws
        for token in sentence.tokens
    )


def pronoun_question(
    chapter: Chapter,
    pronouns: Sequence[Pronoun],
    characters: Mapping[str, Mapping[str, Any]],
    aliases: Mapping[str, str],
    judged: Sequence[str],
) -> str:
    """The user message about the pronouns of the *judged* paragraphs, with every id replaced by its alias."""
    texts = marked_texts(chapter, {pronoun.token_id: pronoun.number for pronoun in pronouns})
    with_pronouns = {pronoun.paragraph_id for pronoun in pronouns}
    question = {
        "characters": {aliases[character_id]: details for character_id, details in characters.items()},
        "paragraphs": [{"id": aliases[paragraph_id], "text": text} for paragraph_id, text in texts.items()],
        "judge": [aliases[paragraph_id] for paragraph_id in judged if paragraph_id in with_pronouns],
    }
    return json.dumps(question, ensure_ascii=False, separators=(",", ":"))


def read_referents(
    answer: str, pronouns: Sequence[Pronoun], genders: Mapping[str, Gender | None], aliases: Mapping[str, str]
) -> dict[str, str] | None:
    """The character id, or ``OTHER``, each pronoun's token id refers to; None when *answer* has no ``pronouns`` object.

    A pronoun is left out when the model is unsure, or names an unknown character or one of the other gender.
    *genders* maps each character id to the character's gender.
    """
    try:
        data = json.loads(answer)
    except ValueError:
        return None
    answers = data.get("pronouns") if isinstance(data, dict) else None
    if not isinstance(answers, dict):
        return None
    character_ids = {alias: real_id for real_id, alias in aliases.items() if real_id in genders}
    referents: dict[str, str] = {}
    for pronoun in pronouns:
        answered = answers.get(pronoun.number)
        if answered == OTHER:
            referents[pronoun.token_id] = OTHER
            continue
        character_id = character_ids.get(answered) if isinstance(answered, str) else None
        if character_id is not None and genders[character_id] in (pronoun.gender, None):
            referents[pronoun.token_id] = character_id
    return referents
