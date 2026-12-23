from typing import Any

import pytest
from pydantic import ValidationError

from dockb.export.template_settings import STANDARD_MANUSCRIPT, PageSettings, TemplateSettings, TextStyle


def changed(**groups: dict[str, Any]) -> TemplateSettings:
    """The standard settings with fields of some groups replaced."""
    stored = STANDARD_MANUSCRIPT.model_dump()
    for group, fields in groups.items():
        stored[group] = {**stored[group], **fields}
    return TemplateSettings.model_validate(stored)


def test_the_standard_manuscript_has_the_specified_page() -> None:
    page = STANDARD_MANUSCRIPT.page
    assert page.size_mm() == (210.0, 297.0)
    assert (page.margin_top_mm, page.margin_bottom_mm, page.margin_left_mm, page.margin_right_mm) == (25.4, 25.4, 25.4, 25.4)
    assert page.chapter_on_new_page


def test_the_standard_manuscript_has_the_specified_styles() -> None:
    settings = STANDARD_MANUSCRIPT
    body = settings.body
    assert (body.font, body.size_pt, body.alignment) == ("Times New Roman", 12, "left")
    assert (body.line_spacing.kind, body.line_spacing.value) == ("multiple", 2)
    assert (body.first_line_indent_mm, body.space_before_pt, body.space_after_pt) == (12.7, 0, 0)
    assert settings.first_paragraph == body
    quote = body.model_copy(update={"first_line_indent_mm": 0, "left_indent_mm": 12.7, "right_indent_mm": 12.7})
    assert settings.reading_quote == settings.writing_quote == quote
    heading = settings.chapter_heading_style
    assert (heading.font, heading.alignment, heading.space_before_pt, heading.space_after_pt) == ("Times New Roman", "center", 72, 24)
    assert (heading.first_line_indent_mm, settings.scene_break_style.first_line_indent_mm) == (0, 0)
    assert settings.scene_break_style.alignment == "center"


def test_the_standard_manuscript_has_the_specified_text_and_extras() -> None:
    settings = STANDARD_MANUSCRIPT
    assert settings.drop_cap.position == "none"
    assert (settings.text.dialogue_quotes, settings.text.scene_break_marker) == ("as_typed", "#")
    assert not settings.text.keep_monospace and not settings.text.keep_sizes
    assert settings.title_page.enabled and settings.title_page.contact_details
    assert settings.title_page.word_count == "nearest_1000"
    header = settings.running_header
    assert (header.enabled, header.position, header.alignment, header.text) == (True, "top", "right", "{name} / {TITLE} / {page}")
    heading = settings.chapter_heading
    assert (heading.label, heading.number, heading.name_shown, heading.capitals) == ("Chapter", "words", False, "as_written")


def test_settings_missing_from_a_stored_template_take_their_standard_values() -> None:
    assert TemplateSettings.model_validate({}) == STANDARD_MANUSCRIPT
    settings = TemplateSettings.model_validate({"drop_cap": {"position": "margin"}, "body": {"size_pt": 11}})
    assert (settings.drop_cap.height_lines, settings.drop_cap.gap_mm) == (3, 0)
    assert (settings.body.size_pt, settings.body.font) == (11, "Times New Roman")


@pytest.mark.parametrize("group", ["reading_quote", "chapter_heading_style", "scene_break_style"])
def test_a_partly_stored_style_is_completed_from_its_own_standard_style(group: str) -> None:
    settings = TemplateSettings.model_validate({group: {"size_pt": 10}})
    assert getattr(settings, group) == getattr(STANDARD_MANUSCRIPT, group).model_copy(update={"size_pt": 10})


def test_us_letter_and_custom_paper_have_their_own_sizes() -> None:
    assert PageSettings(paper="us_letter").size_mm() == (215.9, 279.4)
    assert PageSettings(paper="custom", custom_width_mm=129, custom_height_mm=198).size_mm() == (129, 198)


def test_margins_that_leave_no_room_for_text_are_refused() -> None:
    with pytest.raises(ValidationError, match="room for text"):
        changed(page={"margin_left_mm": 100, "margin_right_mm": 100})
    with pytest.raises(ValidationError, match="room for text"):
        changed(page={"margin_top_mm": 150, "margin_bottom_mm": 140})


@pytest.mark.parametrize(
    "group", ["body", "first_paragraph", "reading_quote", "writing_quote", "chapter_heading_style", "scene_break_style"]
)
def test_indents_that_leave_no_room_for_text_are_refused(group: str) -> None:
    with pytest.raises(ValidationError, match="room for text"):
        changed(**{group: {"left_indent_mm": 80, "right_indent_mm": 75}})


def test_a_first_line_indent_counts_against_the_room_for_text() -> None:
    with pytest.raises(ValidationError, match="room for text"):
        changed(body={"left_indent_mm": 90, "first_line_indent_mm": 60})


def test_a_first_line_cannot_start_outside_the_margin() -> None:
    with pytest.raises(ValidationError, match="margin"):
        changed(body={"left_indent_mm": 5, "first_line_indent_mm": -10})


def test_a_hanging_first_line_within_the_left_indent_is_allowed() -> None:
    assert changed(body={"left_indent_mm": 10, "first_line_indent_mm": -10}).body.first_line_indent_mm == -10


def test_a_heading_without_number_or_name_is_refused() -> None:
    with pytest.raises(ValidationError, match="number or the name"):
        changed(chapter_heading={"number": "none", "name_shown": False})


@pytest.mark.parametrize("text", ["{author}", "{Name} / {page}", "{}", "{ page }"])
def test_an_unknown_placeholder_in_the_running_header_is_refused(text: str) -> None:
    with pytest.raises(ValidationError, match="placeholder"):
        changed(running_header={"text": text})


@pytest.mark.parametrize("text", ["", "{name}{title}{TITLE}{page}", "Draft 2 — {page}"])
def test_known_placeholders_and_plain_text_are_accepted(text: str) -> None:
    assert changed(running_header={"text": text}).running_header.text == text


@pytest.mark.parametrize(
    ("group", "fields"),
    [
        ("body", {"font": " "}),
        ("body", {"font": "Times\nNew"}),
        ("body", {"size_pt": 0}),
        ("body", {"size_pt": float("nan")}),
        ("body", {"alignment": "middle"}),
        ("body", {"space_before_pt": -1}),
        ("body", {"line_spacing": {"kind": "multiple", "value": 0}}),
        ("body", {"line_spacing": {"kind": "multiple", "value": 20}}),
        ("body", {"colour": "red"}),
        ("drop_cap", {"height_lines": 1}),
        ("drop_cap", {"height_lines": 11}),
        ("drop_cap", {"gap_mm": -1}),
        ("drop_cap", {"font": ""}),
        ("page", {"paper": "a5"}),
        ("page", {"margin_top_mm": -1}),
        ("chapter_heading", {"label": "Chapter\x07"}),
        ("text", {"scene_break_marker": "*\n*"}),
        ("text", {"monospace_font": ""}),
        ("title_page", {"word_count": "about"}),
        ("running_header", {"position": "left"}),
    ],
)
def test_a_setting_outside_its_choices_is_refused(group: str, fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        changed(**{group: fields})


def test_a_non_breaking_space_is_allowed_in_text() -> None:
    assert changed(chapter_heading={"label": "Chapter\u00a0No."}).chapter_heading.label == "Chapter\u00a0No."


def test_settings_survive_storage_as_json() -> None:
    settings = changed(drop_cap={"position": "margin", "font": "Garamond"}, page={"paper": "custom", "custom_width_mm": 129})
    assert TemplateSettings.model_validate_json(settings.model_dump_json()) == settings


def test_a_style_can_use_exact_line_spacing() -> None:
    style = TextStyle.model_validate({"line_spacing": {"kind": "exact", "value": 24}})
    assert (style.line_spacing.kind, style.line_spacing.value) == ("exact", 24)
