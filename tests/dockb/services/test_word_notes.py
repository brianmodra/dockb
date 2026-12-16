"""Tests for the word notes: gerunds found in a chapter's paragraphs."""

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
    ("text", "gerunds"),
    [
        ("Running was her escape.", ["Running"]),
        ("Before leaving, he locked the door.", ["leaving"]),
        ("He was tired of waiting.", ["waiting"]),
        ("They stopped talking.", ["talking"]),
        ("She avoided looking at him.", ["looking"]),
        ("She enjoyed walking alone.", ["walking"]),
        ("By lying and cheating, he lost her.", ["lying", "cheating"]),
        ("After having eaten, he slept.", ["having"]),
        ("He was afraid of being watched.", ["being"]),
        ("Kiral is scared of flying, and trying to hide it.", ["flying"]),
        ("She loved reading and writing.", ["reading", "writing"]),
    ],
)
def test_marks_an_ing_word_used_as_a_noun(service: WordNotesService, text: str, gerunds: list[str]) -> None:
    assert _marked(service, text) == gerunds


@pytest.mark.parametrize(
    "text",
    [
        "She was running home.",
        "It was raining and blowing.",
        "The running water was cold.",
        "Smiling, she left.",
        "The man sitting there laughed.",
        "He stood waiting.",
        "He sat looking at the sea.",
        "He saw her standing there.",
        "The sound of a car idling woke her.",
        "The door closed, leaving him alone.",
        "While walking home, he fell.",
        "The meeting was dull.",
        "In the morning he left.",
        "Nothing is missing.",
        "According to him, nothing happened.",
        "She had been going to leave.",
    ],
)
def test_leaves_every_other_ing_word_alone(service: WordNotesService, text: str) -> None:
    assert not _marked(service, text)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Running was her escape.", '"Running" is a gerund: an -ing verb used as a noun. Here it is the subject of "was".'),
        (
            "Before leaving, he locked the door.",
            '"leaving" is a gerund: an -ing verb used as a noun. Here it is the object of the preposition "Before".',
        ),
        ("They stopped talking.", '"talking" is a gerund: an -ing verb used as a noun. Here it is the object of "stopped".'),
        ("She enjoyed walking alone.", '"walking" is a gerund: an -ing verb used as a noun. Here it is the object of "enjoyed".'),
        (
            "He was afraid of being watched.",
            '"being" is a gerund: an -ing verb used as a noun. Here it is the object of the preposition "of".',
        ),
    ],
)
def test_describes_the_word_and_the_part_it_plays(service: WordNotesService, text: str, message: str) -> None:
    (notes,) = service.notes([text], "en-US")
    assert [(note.kind, note.message) for note in notes] == [("gerund", message)]


def test_answers_each_paragraph_in_order(service: WordNotesService) -> None:
    texts = ["He left.", "", "They stopped talking."]
    assert [len(notes) for notes in service.notes(texts, "en-GB")] == [0, 0, 1]


def test_finds_nothing_in_a_language_the_model_does_not_know(service: WordNotesService) -> None:
    assert service.notes(["They stopped talking.", "Before leaving, he slept."], "de") == [[], []]
