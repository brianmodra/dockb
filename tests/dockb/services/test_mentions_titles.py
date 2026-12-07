"""A gendered title before a surname decides which character it names."""

from unittest.mock import MagicMock

import pytest

from dockb.models.base import DataState
from dockb.models.chapter import Chapter, Gender
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.services.mentions import evaluate_chapter_tier1
from dockb.services.speakers import resolve_pronoun

_PUNCTUATION = {".", ","}


def _character(first_name: str, surname: str, gender: Gender | None, *nicknames: str) -> Chapter:
    return Chapter(
        id=first_name.lower(),
        title=first_name,
        category="Character",
        first_name=first_name,
        surname=surname,
        gender=gender,
        nicknames=list(nicknames),
    )


_JEREMIAH = _character("Jeremiah", "Adams", "male", "Adams")
_JAEL = _character("Jael", "Adams", "female")
_KIRAL = _character("Kiral", "Karakas", "male")


def _sentence(text: str) -> Sentence:
    """*text* as tokens split at spaces; capitalised words are proper nouns and subjects."""
    sentence = Sentence(state=DataState.SYNC)
    for word in text.split():
        pos = POS.PUNCT if word in _PUNCTUATION else POS.PROPN if word[0].isupper() else POS.PRON if word in ("he", "she") else POS.VERB
        dep = "nsubj" if pos == POS.PROPN else ""
        sentence.tokens.append(Token(text=word, trailing_ws=" ", pos=pos, dep=dep, state=DataState.SYNC))
    return sentence


def _stamp(text: str, *characters: Chapter) -> dict | None:
    """What tier 1 writes for a paragraph of *text*."""
    paragraph = Paragraph(id="p1", state=DataState.SYNC)
    paragraph.sentences.append(_sentence(text))
    chapter = Chapter(id="c1", title="One", state=DataState.SYNC)
    chapter.paragraphs.append(paragraph)
    mentions_repo, chapter_repo = MagicMock(), MagicMock()
    mentions_repo.paragraph_states.return_value = [{"id": "p1", "state": 1}]
    chapter_repo.load.return_value = chapter
    chapter_repo.list_characters.return_value = list(characters)
    evaluate_chapter_tier1("c1", owner="acct-1", mentions_repo=mentions_repo, chapter_repo=chapter_repo)
    call = mentions_repo.stamp_many.call_args
    return call.args[0][0] if call is not None else None


def _settled(text: str, *characters: Chapter) -> list[str]:
    """The characters tier 1 settles on for a paragraph of *text*, which it must not leave waiting."""
    stamp = _stamp(text, *characters)
    assert stamp is not None and stamp["checked_at"]
    return [verdict["character_id"] for verdict in stamp["verdicts"]]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Miss Adams waited", ["jael"]),
        ("Mrs. Adams waited", ["jael"]),
        ("Mrs . Adams waited", ["jael"]),
        ("Mr Adams waited", ["jeremiah"]),
        ("Adams waited", ["jeremiah"]),
        ("Dr Adams waited", ["jeremiah"]),
        ("Miss Jael Adams waited", ["jael"]),
        ("Miss , Adams waited", ["jeremiah"]),
        ("Miss . Adams waited", ["jeremiah"]),
        ("miss Adams waited", ["jeremiah"]),
        ("Miss Adams met Adams", ["jael", "jeremiah"]),
        ("Miss Karakas waited", []),
        ("Mr Karakas waited", ["kiral"]),
        ("Miss Kiral waited", ["kiral"]),
    ],
)
def test_a_gendered_title_picks_the_characters_of_its_gender(text: str, expected: list[str]) -> None:
    assert _settled(text, _JEREMIAH, _JAEL, _KIRAL) == expected


def test_the_surname_is_linked_to_the_character_the_title_picks() -> None:
    stamp = _stamp("Miss Adams met Adams", _JEREMIAH, _JAEL)
    assert stamp is not None
    assert [link["character_id"] for link in stamp["names"]] == ["jael", "jeremiah"]


def test_a_character_without_a_gender_fits_any_title() -> None:
    assert _settled("Miss Adams waited", _JEREMIAH, _character("Jael", "Adams", None)) == ["jael"]


def test_a_title_that_several_characters_fit_waits_for_the_next_tier() -> None:
    assert _stamp("Miss Adams waited", _JEREMIAH, _JAEL, _character("Ruth", "Adams", "female")) is None


@pytest.mark.parametrize(
    ("before", "pronoun", "expected"),
    [("Miss Adams", "he", None), ("Miss Adams", "she", "jael"), ("Mr Adams", "she", None), ("Mr Adams", "he", "jeremiah")],
)
def test_a_pronoun_passes_by_a_name_whose_title_has_the_other_gender(before: str, pronoun: str, expected: str | None) -> None:
    paragraphs = [[_sentence(f"{before} waited {pronoun} left")]]
    character = resolve_pronoun(pronoun, paragraphs, (0, 0, 3), [_JEREMIAH, _JAEL])
    assert (character.id if character else None) == expected
