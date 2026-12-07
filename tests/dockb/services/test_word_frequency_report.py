"""Tests for the whole word frequency report, as the editor receives it."""

from dockb.models.chapter import Chapter
from dockb.services.word_frequency_report import word_frequency_report

_SENTENCE = [
    ["Then", " ", "ADV", None],
    ["Finch", " ", "PROPN", "owen"],
    ["shook", " ", "VERB", None],
    ["his", " ", "PRON", None],
    ["head", None, None, None],
    [".", "", "PUNCT", None],
]


def test_reports_the_names_and_the_five_lists_of_phrases() -> None:
    characters = [
        Chapter(id="nora", title="Nora", category="Character", first_name="Nora", surname="Finch"),
        Chapter(id="owen", title="Owen", category="Character", first_name="Owen", surname="Finch"),
    ]
    report = word_frequency_report([_SENTENCE, _SENTENCE], characters)
    assert report["names"] == [{"name": "Owen", "count": 2, "character_id": "owen", "forms": [{"text": "Finch", "count": 2}]}]
    assert [[entry["text"] for entry in entries] for entries in report["phrases"]] == [
        ["head", "shook", "then"],
        [],
        ["Finch shook his", "shook his head", "then Finch shook"],
        ["Finch shook his head", "then Finch shook his"],
        ["then Finch shook his head"],
    ]


def test_a_document_without_text_has_empty_lists() -> None:
    assert word_frequency_report([], []) == {"names": [], "phrases": [[], [], [], [], []]}
