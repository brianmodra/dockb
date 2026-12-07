"""Speaker attribution for dialogue spans.

Each dialogue group gets one speaker, inferred from a speech verb and the
proper name or pronoun nearest to it. Names are resolved against the
document's Character chapters; pronouns are resolved by the characters'
``gender`` field. When no single character can be named, the speaker points at
the sentinel chapter ``unresolved`` and keeps the raw reference on the edge.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from dockb.models.chapter import Chapter, Gender, name_entries, name_words
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.models.utterance import UNRESOLVED_CHARACTER_ID
from dockb.services.dialogue import DialogueSpan
from dockb.services.titles import title_gender_before

UNRESOLVED_ID = UNRESOLVED_CHARACTER_ID

SPEECH_VERBS = frozenset(
    {
        "add",
        "answer",
        "argue",
        "ask",
        "call",
        "comment",
        "continue",
        "cry",
        "declare",
        "exclaim",
        "insist",
        "murmur",
        "mutter",
        "observe",
        "reply",
        "repeat",
        "respond",
        "say",
        "shout",
        "sigh",
        "snap",
        "state",
        "tell",
        "whisper",
        "yell",
    }
)

_FEMALE_PRONOUNS = frozenset({"she", "her", "hers", "herself"})
_MALE_PRONOUNS = frozenset({"he", "him", "his", "himself"})
_NAME_HYPHENS = frozenset({"-", "–", "—"})
_NAME_PARTS = frozenset({"compound", "nsubj"})


def pronoun_gender(word: str) -> Gender | None:
    """The gender a pronoun agrees with, when the pronoun is one we know."""
    value = word.casefold()
    if value in _FEMALE_PRONOUNS:
        return "female"
    if value in _MALE_PRONOUNS:
        return "male"
    return None


def _flatten_paragraphs(
    paragraphs: Sequence[Sequence[Sentence]],
) -> list[tuple[int, int, int, Token]]:
    """Every token with its paragraph, sentence, and token position."""
    flat: list[tuple[int, int, int, Token]] = []
    for paragraph_index, paragraph in enumerate(paragraphs):
        for sentence_index, sentence in enumerate(paragraph):
            for token_index, token in enumerate(sentence.tokens):
                flat.append((paragraph_index, sentence_index, token_index, token))
    return flat


def _character_named(
    name: str,
    gender: Gender,
    characters: Sequence[Chapter],
) -> Chapter | None:
    """The uniquely named character with the expected gender, if there is one."""
    words = name_words(name)
    matches = [
        character
        for character in characters
        if character.gender == gender and any(name_words(entry) == words for entry in name_entries(character))
    ]
    return matches[0] if len(matches) == 1 else None


def _title_gender(paragraphs: Sequence[Sequence[Sentence]], position: tuple[int, int, int]) -> Gender | None:
    """The gender of the title directly before the token at *position*, if it has one."""
    paragraph_index, sentence_index, token_index = position
    return title_gender_before(list(paragraphs[paragraph_index][sentence_index].tokens), token_index)


def resolve_pronoun(
    reference: str,
    paragraphs: Sequence[Sequence[Sentence]],
    position: tuple[int, int, int],
    characters: Sequence[Chapter],
) -> Chapter | None:
    """Resolve a pronoun from the nearest prior nsubj name of matching gender."""
    gender = pronoun_gender(reference)
    if gender is None:
        return None

    flat = _flatten_paragraphs(paragraphs)
    start = next((index for index, entry in enumerate(flat) if entry[:3] == position), -1)

    for token_position in range(start - 1, -1, -1):
        token = flat[token_position][3]
        if token.pos != POS.PROPN or token.dep != "nsubj":
            continue
        if _title_gender(paragraphs, flat[token_position][:3]) not in (gender, None):
            continue
        full_name = _proper_name(flat, set(), token_position)
        names = [token.text] if full_name.casefold() == token.text.casefold() else [token.text, full_name]
        for name in names:
            character = _character_named(name, gender, characters)
            if character is not None:
                return character
    return None


@dataclass(frozen=True)
class SpeakerVerdict:
    """The speaker resolved for one dialogue group."""

    group: int
    reference: str
    character_id: str
    method: str
    confidence: float


def find_speakers(  # pylint: disable=too-many-arguments,too-many-locals
    paragraphs: Sequence[Sequence[Sentence]],
    spans: Sequence[DialogueSpan],
    characters: Sequence[Chapter],
    *,
    chapter_repo: Any,
    document_id: str,
    owner: str,
) -> list[SpeakerVerdict]:
    """Resolve one speaker for each dialogue group."""
    if not spans:
        return []

    flat: list[tuple[int, int, int, Token]] = []
    for paragraph_index, paragraph in enumerate(paragraphs):
        for sentence_index, sentence in enumerate(paragraph):
            for token_index, token in enumerate(sentence.tokens):
                flat.append((paragraph_index, sentence_index, token_index, token))

    positioned = _dialogue_tokens(paragraphs, spans)
    inside = {position for positions in positioned.values() for position in positions}
    position_of = {key: position for position, key in enumerate((p, s, t) for p, s, t, _ in flat)}
    groups: dict[int, list[DialogueSpan]] = {}
    for span in spans:
        groups.setdefault(span.group, []).append(span)

    verdicts: list[SpeakerVerdict] = []
    for group, group_spans in sorted(groups.items()):
        anchors = [position_of[position] for span in group_spans for position in positioned[span]]
        attribution = _find_attribution(flat, inside, anchors)
        if attribution:
            reference, kind, token_position = attribution
        else:
            reference, kind, token_position = "", "", None
        character_id, method, confidence = _resolve(
            reference,
            kind,
            characters,
            paragraphs=paragraphs,
            position=token_position,
            chapter_repo=chapter_repo,
            document_id=document_id,
            owner=owner,
        )
        verdicts.append(SpeakerVerdict(group=group, reference=reference, character_id=character_id, method=method, confidence=confidence))
    return verdicts


def _dialogue_tokens(
    paragraphs: Sequence[Sequence[Sentence]],
    spans: Sequence[DialogueSpan],
) -> dict[DialogueSpan, set[tuple[int, int, int]]]:
    """The token positions whose text falls inside each dialogue span."""
    positioned: dict[DialogueSpan, set[tuple[int, int, int]]] = {}
    for span in spans:
        sentence = paragraphs[span.paragraph][span.sentence]
        tokens: set[tuple[int, int, int]] = set()
        position = 0
        for token_index, token in enumerate(sentence.tokens):
            end = position + len(token.text)
            if span.start < end and span.end > position:
                tokens.add((span.paragraph, span.sentence, token_index))
            position += len(token.text) + len(token.trailing_ws)
        positioned[span] = tokens
    return positioned


def _find_attribution(
    flat: Sequence[tuple[int, int, int, Token]],
    inside: set[tuple[int, int, int]],
    anchors: Sequence[int],
) -> tuple[str, str, tuple[int, int, int]] | None:
    """The nearest proper name or pronoun beside the group's speech verb."""
    if not anchors:
        return None
    verbs = [
        position
        for position, (paragraph, sentence, token_index, token) in enumerate(flat)
        if (paragraph, sentence, token_index) not in inside and token.pos == POS.VERB and token.lemma.casefold() in SPEECH_VERBS
    ]
    if not verbs:
        return None

    def verb_score(position: int) -> tuple[int, int, int]:
        distance, after = min((abs(position - anchor), 0 if position > anchor else 1) for anchor in anchors)
        return distance, after, position

    verb = min(verbs, key=verb_score)
    if min(abs(verb - anchor) for anchor in anchors) > 6:
        return None
    return _nearest_candidate(flat, inside, verb)


def _nearest_candidate(
    flat: Sequence[tuple[int, int, int, Token]],
    inside: set[tuple[int, int, int]],
    verb_position: int,
) -> tuple[str, str, tuple[int, int, int]] | None:
    """Search outwards from a speech verb for an attribution token."""
    for distance in range(1, 6):
        for position in (verb_position - distance, verb_position + distance):
            if not 0 <= position < len(flat):
                continue
            paragraph, sentence, token_index, token = flat[position]
            if (paragraph, sentence, token_index) in inside:
                continue
            key = (paragraph, sentence, token_index)
            if token.pos == POS.PRON:
                return token.text, "pronoun", key
            if token.pos == POS.PROPN:
                return _proper_name(flat, inside, position), "name", key
    return None


def _usable_token(
    flat: Sequence[tuple[int, int, int, Token]],
    inside: set[tuple[int, int, int]],
    paragraph: int,
    sentence: int,
    position: int,
) -> Token | None:
    """The token at *position* when it is in the same sentence and outside dialogue."""
    if not 0 <= position < len(flat):
        return None
    token_paragraph, token_sentence, token_index, token = flat[position]
    if (token_paragraph, token_sentence) != (paragraph, sentence):
        return None
    if (token_paragraph, token_sentence, token_index) in inside:
        return None
    return token


def _is_name_hyphen(token: Token) -> bool:
    """Whether *token* is a dependency-marked hyphen inside a name."""
    return token.pos == POS.PUNCT and token.text in _NAME_HYPHENS and token.dep == "punct"


def _hyphenated_part(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    flat: Sequence[tuple[int, int, int, Token]],
    inside: set[tuple[int, int, int]],
    paragraph: int,
    sentence: int,
    position: int,
    direction: int,
) -> str | None:
    """The PROPN joined across a hyphen at *position*, when the tags allow it."""
    token = _usable_token(flat, inside, paragraph, sentence, position)
    if token is None or not _is_name_hyphen(token):
        return None
    neighbour = _usable_token(flat, inside, paragraph, sentence, position + direction)
    if neighbour is None or neighbour.pos != POS.PROPN or neighbour.dep not in _NAME_PARTS:
        return None
    return neighbour.text


def _extend_name(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    words: list[str],
    flat: Sequence[tuple[int, int, int, Token]],
    inside: set[tuple[int, int, int]],
    paragraph: int,
    sentence: int,
    position: int,
    direction: int,
) -> None:
    """Extend *words* from *position* in one direction across name tokens."""
    cursor = position + direction
    while True:
        token = _usable_token(flat, inside, paragraph, sentence, cursor)
        if token is None:
            return
        word: str | None
        if token.pos == POS.PROPN:
            word = token.text
        elif _is_name_hyphen(token):
            word = _hyphenated_part(flat, inside, paragraph, sentence, cursor, direction)
            cursor += direction
        else:
            return
        if word is None:
            return
        if direction < 0:
            words.insert(0, word)
        else:
            words.append(word)
        cursor += direction


def _proper_name(
    flat: Sequence[tuple[int, int, int, Token]],
    inside: set[tuple[int, int, int]],
    position: int,
) -> str:
    """Collect adjacent PROPN tokens around *position* into one name."""
    paragraph, sentence, _, _ = flat[position]
    words = [flat[position][3].text]
    _extend_name(words, flat, inside, paragraph, sentence, position, -1)
    _extend_name(words, flat, inside, paragraph, sentence, position, 1)
    return " ".join(words)


def _resolve(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    reference: str,
    kind: str,
    characters: Sequence[Chapter],
    *,
    paragraphs: Sequence[Sequence[Sentence]],
    position: tuple[int, int, int] | None,
    chapter_repo: Any,
    document_id: str,
    owner: str,
) -> tuple[str, str, float]:
    """Map a raw attribution to a character id, falling back to the sentinel."""
    if not reference:
        return UNRESOLVED_ID, "unresolved", 0.0

    if kind == "name":
        words = name_words(reference)
        found = chapter_repo.find_character_by_name(document_id, [word.lower() for word in words], owner)
        if found and found.get("id"):
            return str(found["id"]), "name", 1.0
        return UNRESOLVED_ID, "unresolved", 0.0

    if kind == "pronoun":
        if position is not None:
            contextual = resolve_pronoun(reference, paragraphs, position, characters)
            if contextual is not None:
                return contextual.id, "pronoun", 0.8
        gender = pronoun_gender(reference)
        if gender is not None:
            matches = [chapter for chapter in characters if chapter.category == "Character" and chapter.gender == gender]
            if len(matches) == 1:
                return matches[0].id, "gender", 0.8
    return UNRESOLVED_ID, "unresolved", 0.0
