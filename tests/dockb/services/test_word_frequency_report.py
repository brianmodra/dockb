"""Tests for the whole word frequency report, as the editor receives it."""

from dockb.models.chapter import Chapter
from dockb.repositories.chapter_repository import SentenceTokens
from dockb.services.word_frequency_report import word_frequency_report

_SENTENCE = [
    ["Then", " ", "ADV", None],
    ["Finch", " ", "PROPN", "owen"],
    ["shook", " ", "VERB", None],
    ["his", " ", "PRON", None],
    ["head", None, None, None],
    [".", "", "PUNCT", None],
]


def _sentence(paragraph_id: str, chapter_id: str = "c1") -> SentenceTokens:
    return SentenceTokens(chapter_id, paragraph_id, _SENTENCE)


def test_reports_the_names_and_the_five_lists_of_phrases() -> None:
    characters = [
        Chapter(id="nora", title="Nora", category="Character", first_name="Nora", surname="Finch"),
        Chapter(id="owen", title="Owen", category="Character", first_name="Owen", surname="Finch"),
    ]
    report = word_frequency_report([_sentence("p1"), _sentence("p2")], characters)
    assert report["names"] == [{"name": "Owen", "count": 2, "character_id": "owen", "forms": [{"text": "Finch", "count": 2}]}]
    assert [[entry["text"] for entry in entries] for entries in report["phrases"]] == [
        ["head", "shook", "then"],
        [],
        ["Finch shook his", "shook his head", "then Finch shook"],
        ["Finch shook his head", "then Finch shook his"],
        ["then Finch shook his head"],
    ]


def test_reports_the_words_repeated_close_together() -> None:
    close = word_frequency_report([_sentence("p1"), _sentence("p1")], [])
    assert close["close_repeats"] == [{"text": "head", "count": 2}, {"text": "shook", "count": 2}, {"text": "then", "count": 2}]


def test_paragraphs_far_apart_or_in_other_chapters_are_not_close() -> None:
    fillers = [SentenceTokens("c1", f"p{number}", [["…", "", "PUNCT", None]]) for number in range(3)]
    assert word_frequency_report([_sentence("first"), *fillers, _sentence("last")], [])["close_repeats"] == []
    assert word_frequency_report([_sentence("p1", "c1"), _sentence("p2", "c2")], [])["close_repeats"] == []


def test_a_document_without_text_has_empty_lists() -> None:
    assert word_frequency_report([], []) == {"names": [], "phrases": [[], [], [], [], []], "close_repeats": []}
