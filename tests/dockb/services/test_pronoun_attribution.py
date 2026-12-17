"""Which character each "he" and "she" refers to, as the model answers it."""

import json

import pytest

from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.services.pronoun_attribution import OTHER, PRONOUN_PROMPT, list_pronouns, marked_texts, pronoun_question, read_referents

_ALIASES = {"p1": "P1", "p2": "P2", "mary": "C1", "john": "C2"}
_GENDERS = {"mary": "female", "john": "male", "robin": None}


def _paragraph(paragraph_id: str, *sentences: str) -> Paragraph:
    paragraph = Paragraph(id=paragraph_id, state=DataState.SYNC)
    for number, text in enumerate(sentences):
        sentence = Sentence(id=f"{paragraph_id}-s{number}", state=DataState.SYNC)
        words = text.split()
        for index, word in enumerate(words):
            trailing_ws = " " if index + 1 < len(words) else ""
            sentence.tokens.append(Token(id=f"{paragraph_id}-{number}-{word}", text=word, trailing_ws=trailing_ws, state=DataState.SYNC))
        paragraph.sentences.append(sentence)
    return paragraph


def _chapter() -> Chapter:
    chapter = Chapter(id="c1", title="Opening", state=DataState.SYNC)
    chapter.paragraphs.append(_paragraph("p1", "Mary waited"))
    chapter.paragraphs.append(_paragraph("p2", "She saw him", "They left with her"))
    return chapter


def test_each_he_or_she_word_is_numbered_by_paragraph_and_place() -> None:
    assert [(pronoun.number, pronoun.paragraph_id, pronoun.token_id) for pronoun in list_pronouns(_chapter())] == [
        ("2.1", "p2", "p2-0-She"),
        ("2.2", "p2", "p2-0-him"),
        ("2.3", "p2", "p2-1-her"),
    ]


def test_a_mark_follows_its_word_in_braces() -> None:
    assert marked_texts(_chapter(), {"p2-0-She": "C1", "p2-0-him": "other"}) == {
        "p1": "Mary waited",
        "p2": "She{C1} saw him{other} They left with her",
    }


def test_the_question_holds_the_characters_the_numbered_text_and_the_paragraphs_to_judge() -> None:
    characters = {"mary": {"first_name": "Mary"}, "john": {"first_name": "John"}}

    question = json.loads(pronoun_question(_chapter(), list_pronouns(_chapter()), characters, _ALIASES, ["p1", "p2"]))

    assert question == {
        "characters": {"C1": {"first_name": "Mary"}, "C2": {"first_name": "John"}},
        "paragraphs": [{"id": "P1", "text": "Mary waited"}, {"id": "P2", "text": "She{2.1} saw him{2.2} They left with her{2.3}"}],
        "judge": ["P2"],
    }


def test_the_instructions_warn_that_a_pronoun_can_mean_somebody_without_an_entry() -> None:
    assert "The list of characters is not complete" in PRONOUN_PROMPT


def _read(answers: object) -> dict[str, str] | None:
    return read_referents(json.dumps({"pronouns": answers}), list_pronouns(_chapter()), _GENDERS, _ALIASES | {"robin": "C3"})


def test_an_answer_is_read_as_the_word_and_the_character_it_means() -> None:
    assert _read({"2.1": "C1", "2.2": "other", "2.3": "C1"}) == {"p2-0-She": "mary", "p2-0-him": OTHER, "p2-1-her": "mary"}


@pytest.mark.parametrize("answer", ["unsure", "C9", "mary", "C2", None, ["C1"]])
def test_an_unsettled_unknown_or_wrong_gender_answer_leaves_the_word_out(answer: object) -> None:
    assert _read({"2.1": answer, "2.2": "C2"}) == {"p2-0-him": "john"}


def test_a_character_without_a_gender_can_be_he_or_she() -> None:
    assert _read({"2.1": "C3", "2.2": "C3"}) == {"p2-0-She": "robin", "p2-0-him": "robin"}


def test_a_number_the_question_did_not_hold_is_ignored() -> None:
    assert not _read({"7.1": "C1"})


@pytest.mark.parametrize("text", ["not json", "[]", "{}", '{"pronouns": []}'])
def test_an_answer_without_a_pronouns_object_is_no_answer(text: str) -> None:
    assert read_referents(text, list_pronouns(_chapter()), _GENDERS, _ALIASES) is None
