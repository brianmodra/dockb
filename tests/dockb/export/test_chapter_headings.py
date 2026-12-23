import pytest

from dockb.export.chapter_headings import chapter_name, heading_lines, number_chapters
from dockb.export.template_settings import ChapterHeadingSettings

TITLES = ["Prologue 0", "Opening 1", "Opening 2", "Opening 3", "Opening 4", "Setup 5", "Setup 8", "Epilogue 9"]


def heading(title: str, chapter_number: int | None = 6, /, **settings: object) -> list[str]:
    return heading_lines(title, chapter_number, ChapterHeadingSettings.model_validate(settings))


def test_chapters_are_numbered_by_position_and_the_numbers_in_their_titles_are_ignored() -> None:
    assert number_chapters(TITLES) == [None, 1, 2, 3, 4, 5, 6, None]


def test_a_prologue_or_epilogue_is_recognised_in_any_case_and_with_no_number() -> None:
    assert number_chapters(["PROLOGUE", "Start 1", "epilogue - 2"]) == [None, 1, None]


def test_a_chapter_whose_name_only_begins_with_prologue_is_counted() -> None:
    assert number_chapters(["Prologue to War 1", "Setup 2"]) == [1, 2]


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("Setup 8", "Setup"),
        ("Setup 5b", "Setup"),
        ("Break Into 3 - 53", "Break Into 3"),
        ("Finale: 60", "Finale"),
        ("Finale – 60", "Finale"),
        ("Finale — 60", "Finale"),
        ("Bad Guys Close In 48 Jael", "Bad Guys Close In"),
        ("The Long Night", "The Long Night"),
        ("12", "12"),
        ("- 12", "- 12"),
    ],
)
def test_a_name_is_the_title_up_to_its_number(title: str, name: str) -> None:
    assert chapter_name(title) == name


def test_the_standard_heading_is_the_label_and_the_number_in_words() -> None:
    assert heading("Setup 8") == ["Chapter Six"]


def test_the_number_can_be_digits() -> None:
    assert heading("Setup 8", number="digits") == ["Chapter 6"]


def test_an_empty_label_leaves_the_number_alone() -> None:
    assert heading("Setup 8", label="") == ["Six"]


def test_the_name_can_follow_on_the_same_line() -> None:
    assert heading("Setup 8", name_shown=True) == ["Chapter Six: Setup"]


def test_the_name_can_be_on_the_next_line() -> None:
    assert heading("Setup 8", name_shown=True, name_position="next_line") == ["Chapter Six", "Setup"]


@pytest.mark.parametrize("position", ["same_line", "next_line"])
def test_a_name_with_nothing_before_it_stands_alone(position: str) -> None:
    assert heading("Setup 8", label="", number="none", name_shown=True, name_position=position) == ["Setup"]


def test_a_label_without_a_number_still_precedes_the_name() -> None:
    assert heading("Setup 8", number="none", name_shown=True) == ["Chapter: Setup"]


def test_capitals_apply_to_the_whole_heading() -> None:
    assert heading("Setup 8", name_shown=True, name_position="next_line", capitals="all") == ["CHAPTER SIX", "SETUP"]


@pytest.mark.parametrize("name_shown", [True, False])
def test_a_prologue_is_headed_by_that_word_alone(name_shown: bool) -> None:
    assert heading("Prologue 0", None, name_shown=name_shown) == ["Prologue"]


def test_a_prologue_follows_the_capitals_setting() -> None:
    assert heading("Prologue 0", None, capitals="all") == ["PROLOGUE"]
