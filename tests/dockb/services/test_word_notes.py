"""Tests for the word notes: actions that a chapter's paragraphs turn into things."""

from __future__ import annotations

import pytest
import spacy

from dockb.services.word_notes import WordNotesService


@pytest.fixture(scope="module", name="service")
def _service() -> WordNotesService:
    return WordNotesService(spacy.load("en_core_web_sm"))


def _marked(service: WordNotesService, text: str) -> list[str]:
    (notes,) = service.notes([text], "en-US")
    return [text[note.start : note.end] for note in notes]


@pytest.mark.parametrize(
    ("text", "marked"),
    [
        ("His approaching the building worried her.", ["His approaching"]),
        ("His approaching the door made her nervous.", ["His approaching"]),
        ("Her continuing to argue annoyed him.", ["Her continuing"]),
        (
            "His continuing to question her despite her repeated refusals was beginning to irritate her.",
            ["His continuing"],
        ),
        ("I hope that you appreciate my offering you this opportunity.", ["my offering"]),
        ("Her being late annoyed him.", ["Her being"]),
    ],
)
def test_marks_an_owned_action_with_its_own_object(service: WordNotesService, text: str, marked: list[str]) -> None:
    assert _marked(service, text) == marked


@pytest.mark.parametrize(
    ("text", "marked"),
    [
        ("The prospect of fighting frightened him.", ["prospect of fighting"]),
        ("The thought of leaving her made him sick.", ["thought of leaving"]),
        ("His way of speaking irritated her.", ["way of speaking"]),
        ("The idea of going home appealed to her.", ["idea of going"]),
        ("His habit of biting his nails annoyed her.", ["habit of biting"]),
    ],
)
def test_marks_an_abstract_subject_made_of_an_action(service: WordNotesService, text: str, marked: list[str]) -> None:
    assert _marked(service, text) == marked


@pytest.mark.parametrize(
    "text",
    [
        "He hated waiting.",
        "She enjoyed singing.",
        "Perhaps leaving was the answer.",
        "He was tired of pretending.",
        "She left without looking back.",
        "He kept questioning her.",
        "He wouldn't stop complaining.",
        "The shouting stopped.",
        "His breathing slowed.",
        "Her crying woke the baby.",
        "She heard his breathing.",
        "They do not appreciate my singing.",
        "He hated her smoking in the house.",
        "She considers her life's work editing.",
        "Sal's one desire was eliminating her rival.",
        "My cat's favorite activity is sleeping.",
        "The smell of cooking filled the house.",
        "The sound of crying came from upstairs.",
        "He couldn't bear the thought of leaving her.",
        "There was no way of knowing.",
        "In the middle of eating, he stopped.",
        "A corkscrew is a tool for taking corks out of bottles.",
        "His disdain for telecommuting was widely known.",
        "Running is her favorite form of exercise.",
        "Being the boss made Jeff feel uneasy.",
        "She got the money by selling the car.",
        "She was running home.",
        "The running water was cold.",
        "Smiling, she left.",
        "He stood waiting.",
        "She watched his hands moving across the keys.",
        "His heart was pounding in his chest.",
        "The door closed, leaving him alone.",
        "After having eaten, he slept.",
        "He was afraid of being watched.",
    ],
)
def test_leaves_ordinary_ing_words_alone(service: WordNotesService, text: str) -> None:
    assert not _marked(service, text)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "His approaching the building worried her.",
            '"His approaching" turns an action into a thing. It is usually more direct with "he" as the one who acts '
            'and "approach" as the verb.',
        ),
        (
            "Tom's approaching the building worried her.",
            '"Tom\'s approaching" turns an action into a thing. It is usually more direct with "Tom" as the one who acts '
            'and "approach" as the verb.',
        ),
        (
            "The prospect of fighting frightened him.",
            '"prospect of fighting" turns an action into a thing. It is usually more direct to say who would '
            '"fight", with "fight" as the verb.',
        ),
    ],
)
def test_explains_the_mark(service: WordNotesService, text: str, message: str) -> None:
    (notes,) = service.notes([text], "en-US")
    assert [(note.kind, note.message) for note in notes] == [("gerund", message)]


def test_answers_each_paragraph_in_order(service: WordNotesService) -> None:
    texts = ["He left.", "", "His approaching the door made her nervous."]
    assert [len(notes) for notes in service.notes(texts, "en-GB")] == [0, 0, 1]


def test_finds_nothing_in_a_language_the_model_does_not_know(service: WordNotesService) -> None:
    assert service.notes(["His approaching the door made her nervous."], "de") == [[]]
