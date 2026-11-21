"""Focused tests for deterministic pronoun resolution."""

from dockb.models.chapter import Chapter
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.services.speakers import pronoun_gender, resolve_pronoun


def _token(text: str, pos: POS, *, dep: str = "") -> Token:
    return Token(text=text, pos=pos, dep=dep, trailing_ws=" ")


def _sentence(sentence_id: str, *tokens: Token) -> Sentence:
    return Sentence(id=sentence_id, tokens=list(tokens))


def _character(character_id: str, gender: str, name: str) -> Chapter:
    return Chapter(id=character_id, category="Character", title=name, first_name=name, gender=gender)  # type: ignore[arg-type]


def test_pronoun_gender_maps_known_pronouns() -> None:
    assert pronoun_gender("She") == "female"
    assert pronoun_gender("him") == "male"
    assert pronoun_gender("they") is None


def test_resolves_from_the_current_paragraph() -> None:
    paragraphs = [[_sentence("s1", _token("Mary", POS.PROPN, dep="nsubj"), _token("left", POS.VERB), _token("she", POS.PRON))]]
    characters = [_character("c1", "female", "Mary"), _character("c2", "male", "John")]

    resolved = resolve_pronoun("she", paragraphs, (0, 0, 2), characters)

    assert resolved is not None and resolved.id == "c1"


def test_resolves_from_a_previous_paragraph() -> None:
    paragraphs = [
        [_sentence("s1", _token("Mary", POS.PROPN, dep="nsubj"), _token("left", POS.VERB))],
        [_sentence("s2", _token("she", POS.PRON), _token("returned", POS.VERB))],
    ]
    characters = [_character("c1", "female", "Mary")]

    resolved = resolve_pronoun("she", paragraphs, (1, 0, 0), characters)

    assert resolved is not None and resolved.id == "c1"


def test_a_gender_mismatch_stays_unresolved() -> None:
    paragraphs = [[_sentence("s1", _token("Mary", POS.PROPN, dep="nsubj"), _token("he", POS.PRON))]]
    characters = [_character("c1", "female", "Mary")]

    assert resolve_pronoun("he", paragraphs, (0, 0, 1), characters) is None


def test_nearest_matching_subject_wins() -> None:
    paragraphs = [
        [
            _sentence(
                "s1",
                _token("Mary", POS.PROPN, dep="nsubj"),
                _token("Jane", POS.PROPN, dep="nsubj"),
                _token("she", POS.PRON),
            )
        ]
    ]
    characters = [_character("c1", "female", "Mary"), _character("c2", "female", "Jane")]

    resolved = resolve_pronoun("she", paragraphs, (0, 0, 2), characters)

    assert resolved is not None and resolved.id == "c2"


def test_resolves_a_hyphenated_subject_name() -> None:
    paragraphs = [
        [
            _sentence(
                "s1",
                _token("Jer", POS.PROPN, dep="compound"),
                _token("-", POS.PUNCT, dep="punct"),
                _token("bear", POS.PROPN, dep="nsubj"),
                _token("she", POS.PRON),
            )
        ]
    ]
    character = Chapter(id="c1", category="Character", title="Jer-bear", nicknames=["Jer-bear"], gender="female")  # type: ignore[arg-type]

    resolved = resolve_pronoun("she", paragraphs, (0, 0, 3), [character])

    assert resolved is not None and resolved.id == "c1"
