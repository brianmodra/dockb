"""Tests for detect_changes — paragraph-level change detection."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from dockb.exceptions import ChapterMismatchError
from dockb.infrastructure.changes.detect_changes import (
    ChangedParagraph,
    NewParagraph,
    detect_changes,
)
from dockb.models.chapter import Chapter
from dockb.models.formatting import Decoration, FormatRun, Style, Weight
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import SceneBreak
from dockb.models.sentence import Sentence
from dockb.models.token import Token


def _chapter(paragraphs: list[tuple[str, list[str]]]) -> Chapter:
    """Build a hydrated chapter from ``(par_id, sentence_texts)`` tuples."""
    chapter = Chapter(id="c-1")
    for par_id, sentence_texts in paragraphs:
        paragraph = Paragraph(id=par_id)
        for sentence_text in sentence_texts:
            sentence = Sentence()
            sentence.set_text(sentence_text)
            paragraph.sentences.append(sentence)
        chapter.paragraphs.append(paragraph)
    return chapter


def _span(par_id: str, *lines: str) -> str:
    """A canonical paragraph identity span holding one sentence line per *line*."""
    return f'<span data-par-id="{par_id}">\n' + "\n".join(lines) + "\n</span>"


def _front_matter(chapter_id: str = "c-1") -> str:
    return f'---\nid: "{chapter_id}"\ntitle: "T"\n---\n\n'


def _front_matter_with_act(act: str = "Act I", chapter_id: str = "c-1") -> str:
    return f'---\nid: "{chapter_id}"\ntitle: "T"\nact: "{act}"\n---\n\n'


def _get_old(old: Chapter) -> Callable[[str], Chapter | None]:
    """A get_chapter stub returning *old* for its own id, None otherwise."""

    def get(chapter_id: str) -> Chapter | None:
        return old if chapter_id == old.id else None

    return get


def _no_create(*_args, **_kwargs) -> Chapter:
    raise AssertionError("create_chapter should not be called")


def _no_get(*_args, **_kwargs) -> Chapter | None:
    raise AssertionError("get_chapter should not be called")


def test_changed_paragraph_carries_new_text():
    old = _chapter([("par-1", ["First sentence. ", "Second sentence."])])
    body = _span("par-1", "First sentence changed.", "Second sentence.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First sentence changed.\nSecond sentence.")]
    assert not diff.new


def test_character_front_matter_parses_onto_the_diff():
    front = (
        "---\ntitle: Karakas\ncategory: Character\n"
        "first_name: Kiral\nsurname: Karakas\nmiddle_names: [Edgar, John]\n"
        "nicknames: [Adams, Jer, Jer-bear]\nage: 34\nlocation: York\ngender: male\n---\n\n"
    )
    body = _span("par-1", "Name: Kiral Karakas.")

    diff = detect_changes(front + body, _no_get, lambda *_: Chapter(id="c-1"))

    assert diff.first_name == "Kiral"
    assert diff.surname == "Karakas"
    assert diff.middle_names == ["Edgar", "John"]
    assert diff.nicknames == ["Adams", "Jer", "Jer-bear"]
    assert diff.age == 34
    assert diff.location == "York"
    assert diff.gender == "male"


def test_gender_front_matter_accepts_female_and_rejects_other_values():
    front = "---\ntitle: Karakas\ncategory: Character\ngender: female\n---\n\n"
    diff = detect_changes(front + _span("par-1", "Body."), _no_get, lambda *_: Chapter(id="c-1"))
    assert diff.gender == "female"

    invalid = "---\ntitle: Karakas\ncategory: Character\ngender: other\n---\n\n"
    with pytest.raises(ValueError, match="gender"):
        detect_changes(invalid + _span("par-1", "Body."), _no_get, lambda *_: Chapter(id="c-1"))


def test_pov_front_matter_parses_onto_the_diff():
    front = "---\ntitle: C\npov: Karakas\n---\n\n"
    diff = detect_changes(front + _span("par-1", "Text."), _no_get, lambda *_: Chapter(id="c-1"))
    assert diff.pov == "Karakas"

    empty_value = detect_changes("---\ntitle: C\npov:\n---\n\n" + _span("par-1", "Text."), _no_get, lambda *_: Chapter(id="c-1"))
    assert empty_value.pov == ""

    absent = detect_changes(_front_matter() + _span("par-1", "Text."), _get_old(_chapter([("par-1", ["Text."])])), _no_create)
    assert absent.pov is None


def test_absent_character_front_matter_leaves_defaults():
    old = _chapter([("par-1", ["First sentence."])])
    body = _span("par-1", "First sentence.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.first_name == ""
    assert diff.surname == ""
    assert not diff.middle_names
    assert not diff.nicknames
    assert diff.age is None
    assert diff.location == ""
    assert diff.gender is None


def test_layout_change_with_identical_text_marks_changed():
    old = _chapter([("par-1", ["First sentence."])])
    old.paragraphs[0].layout_kind = "quoted"
    old.paragraphs[0].layout_variant = "reading"
    body = '<span data-par-id="par-1" data-layout-kind="quoted" data-layout-variant="writing">\nFirst sentence.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First sentence.", layout_kind="quoted", layout_variant="writing")]
    assert not diff.new


def test_formatting_change_with_identical_text_marks_changed():
    old = _chapter([("par-1", ["Hello wide world."])])
    body = '<span data-par-id="par-1">\nHello <span style="font-style: italic">wide </span>world.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [
        ChangedParagraph(
            par_id="par-1",
            text="Hello wide world.",
            format_runs=[FormatRun(6, 11, style=Style.ITALIC)],
        )
    ]


def test_italic_and_underline_read_as_one_run_with_both():
    old = _chapter([("par-1", ["Hello wide world."])])
    body = '<span data-par-id="par-1">\nHello <span style="font-style: italic; text-decoration: underline">wide </span>world.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed[0].format_runs == [FormatRun(6, 11, style=Style.ITALIC, decoration=Decoration.UNDERLINE)]


def test_an_underline_written_as_a_font_style_reads_as_a_decoration():
    old = _chapter([("par-1", ["Hello wide world."])])
    body = '<span data-par-id="par-1">\nHello <span style="font-style: underline">wide </span>world.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed[0].format_runs == [FormatRun(6, 11, decoration=Decoration.UNDERLINE)]


def test_new_paragraph_carries_format_runs():
    old = _chapter([])
    body = '<span data-par-id="par-9">\nHello <span style="font-weight: bold">wide</span>.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [
        NewParagraph(
            text="Hello wide.",
            after_id=None,
            format_runs=[FormatRun(6, 10, weight=Weight.BOLD)],
        )
    ]


def test_removing_the_layout_marks_changed():
    old = _chapter([("par-1", ["First sentence."])])
    old.paragraphs[0].layout_kind = "quoted"
    old.paragraphs[0].layout_variant = "writing"
    body = _span("par-1", "First sentence.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First sentence.")]
    assert not diff.new


def test_span_layout_attributes_parse_into_changed_paragraph():
    old = _chapter([("par-1", ["First sentence. ", "Second sentence."])])
    body = (
        '<span data-par-id="par-1" data-layout-kind="quoted" data-layout-variant="reading">'
        "\nFirst sentence changed.\nSecond sentence.\n</span>"
    )

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [
        ChangedParagraph(
            par_id="par-1",
            text="First sentence changed.\nSecond sentence.",
            layout_kind="quoted",
            layout_variant="reading",
        )
    ]


def test_data_mentions_attribute_is_ignored():
    old = _chapter([("par-1", ["First sentence. ", "Second sentence."])])
    body = '<span data-par-id="par-1" data-mentions="Veronica,Jael">' + "\nFirst sentence changed.\nSecond sentence.\n</span>"

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First sentence changed.\nSecond sentence.")]
    assert not diff.new


def test_span_layout_attributes_parse_into_new_paragraph():
    old = _chapter([("par-0", ["Existing paragraph."])])
    body = (
        _span("par-0", "Existing paragraph.")
        + "\n\n"
        + '<span data-layout-kind="quoted" data-layout-variant="writing" data-par-id="fresh">\nQuoted paragraph.\n</span>'
    )

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [NewParagraph(text="Quoted paragraph.", layout_kind="quoted", layout_variant="writing", after_id="par-0")]
    assert not diff.deleted


def test_legacy_quote_type_still_parses_into_layout():
    old = _chapter([("par-0", ["Existing paragraph."])])
    body = (
        _span("par-0", "Existing paragraph.") + "\n\n" + '<span data-quote-type="writing" data-par-id="fresh">\nQuoted paragraph.\n</span>'
    )

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [NewParagraph(text="Quoted paragraph.", layout_kind="quoted", layout_variant="writing", after_id="par-0")]


def test_unchanged_paragraph_is_omitted():
    old = _chapter([("par-1", ["First.\n", "Second."])])
    body = _span("par-1", "First.", "Second.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert not diff
    assert not diff.changed
    assert not diff.new
    assert not diff.deleted


def test_sentence_plain_text_round_trip_is_unchanged():
    old = _chapter([("par-1", ["First.", "Second."])])
    body = _span("par-1", "First.", "Second.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert not diff
    assert not diff.changed
    assert not diff.new
    assert not diff.deleted


def test_span_free_block_is_new_without_split():
    old = _chapter([("par-1", ["Known."])])
    body = "Plain paragraph. Second sentence."

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [NewParagraph(text="Plain paragraph. Second sentence.", at_start=True)]
    assert not diff.changed
    assert diff.deleted == ["par-1"]


@pytest.mark.parametrize(
    ("block", "text", "italics"),
    [
        ('He said <span style="font-style: italic">no</span>.', "He said no.", ["no"]),
        ('<span style="font-style: italic">No</span> & <span style="font-style: italic">no</span>.', "No & no.", ["No", "no"]),
        ('<span style="font-style: italic">No.</span>', "No.", ["No."]),
    ],
)
def test_a_new_paragraph_keeps_its_formatting(block, text, italics):
    old = _chapter([("par-1", ["One."])])

    diff = detect_changes(_front_matter() + _span("par-1", "One.") + "\n\n" + block, _get_old(old), _no_create)

    assert [new.text for new in diff.new] == [text]
    assert [(text[run.start : run.end], run.style) for run in diff.new[0].format_runs] == [(words, Style.ITALIC) for words in italics]


def test_span_bearing_block_with_unknown_id_is_new():
    old = _chapter([("par-1", ["Known."])])
    body = _span("ghost", "Unknown paragraph.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [NewParagraph(text="Unknown paragraph.", at_start=True)]
    assert diff.deleted == ["par-1"]
    assert "ghost" not in diff.deleted


def test_paragraph_absent_from_new_file_is_deleted():
    old = _chapter(
        [
            ("par-1", ["First. "]),
            ("par-2", ["Second."]),
            ("par-3", ["Third. "]),
        ]
    )
    body = _span("par-2", "Second.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.deleted == ["par-1", "par-3"]
    assert not diff.changed
    assert not diff.new


def test_empty_body_deletes_everything():
    old = _chapter([("par-1", ["First. "]), ("par-2", ["Second. "])])

    diff = detect_changes(_front_matter(), _get_old(old), _no_create)

    assert diff.deleted == ["par-1", "par-2"]
    assert not diff.changed
    assert not diff.new


def test_span_inner_content_is_html_unescaped():
    old = _chapter([("par-1", ['A <span> tag & "quotes".'])])
    body = _span("par-1", "A &lt;span&gt; tag &amp; &quot;quotes&quot;.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert not diff


def test_mid_sentence_newline_inside_span_is_preserved():
    old = _chapter([("par-1", ["First\nline. Still first."])])
    body = _span("par-1", "First\nline. Still first.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert not diff


def test_dirty_old_paragraph_compared_as_opaque_string():
    old_chapter = Chapter(id="c-1")
    paragraph = Paragraph(id="par-1")
    paragraph.set_text("Hand typed. ")
    old_chapter.paragraphs.append(paragraph)
    body = '<span data-par-id="par-1">\nHand typed. \n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old_chapter), _no_create)

    assert not diff


def test_whitespace_ending_a_line_is_not_a_change():
    old = _chapter([("par-1", ["Hello world."])])
    body = '<span data-par-id="par-1">\nHello world. \n</span>'

    assert not detect_changes(_front_matter() + body, _get_old(old), _no_create)


def test_merge_is_delete_plus_changed():
    old = _chapter([("par-1", ["A. "]), ("par-2", ["B. "])])
    body = _span("par-1", "A. B.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="A. B.")]
    assert diff.deleted == ["par-2"]
    assert not diff.new


def test_loose_text_in_span_bearing_block_is_kept_in_place():
    old = _chapter([("par-1", ["One.", "Four."])])
    body = '<span data-par-id="par-1">\nOne.\n</span>\n' + "Loose two. Loose three.\n" + '<span data-par-id="par-1">\nFour.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="One.\nLoose two. Loose three.\nFour.")]
    assert not diff.deleted


def test_appended_line_after_closing_span_belongs_to_paragraph():
    old = _chapter([("par-1", ["Known."])])
    body = _span("par-1", "Known.") + "\nAppended sentence."

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="Known.\nAppended sentence.")]


def test_edit_inside_paragraph_span_is_detected():
    old = _chapter([("par-1", ["First.\n", "Second."])])
    body = _span("par-1", "First.", "Second — tweaked.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First.\nSecond — tweaked.")]


def test_mixed_changed_and_new_and_deleted():
    old = _chapter(
        [
            ("par-1", ["Old one. "]),
            ("par-2", ["Two."]),
            ("par-3", ["Three. "]),
        ]
    )
    body = _span("par-1", "New one.") + "\n\n" + _span("par-4", "Fresh.") + "\n\n" + _span("par-2", "Two.") + "\n\n" + "Hand typed block."

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="New one.")]
    assert diff.deleted == ["par-3"]
    assert diff.new[-1] == NewParagraph(text="Hand typed block.", after_id="par-2")
    assert NewParagraph(text="Fresh.", after_id="par-1") in diff.new
    assert not any(changed.par_id == "par-2" for changed in diff.changed)


def test_diff_carries_the_resolved_chapter_id():
    old = _chapter([("par-1", ["First. "])])
    body = _span("par-1", "First.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.chapter_id == "c-1"


def test_no_front_matter_is_a_new_chapter():
    created_ids: list[str | None] = []
    created_titles: list[str] = []
    created = Chapter(id="c-fresh")

    def create_chapter(chapter_id: str | None, title: str) -> Chapter:
        created_ids.append(chapter_id)
        created_titles.append(title)
        return created

    diff = detect_changes("Brand new paragraph. Second sentence.", _no_get, create_chapter, title_fallback="Fallback")

    assert created_ids == [None]
    assert created_titles == ["Fallback"]
    assert diff.chapter_id == "c-fresh"
    assert diff.title == "Fallback"
    assert diff.front_id is None
    assert diff.created is True
    assert diff.new == [NewParagraph(text="Brand new paragraph. Second sentence.")]
    assert not diff.deleted


def test_front_matter_without_id_is_a_new_chapter():
    created = Chapter(id="c-fresh")
    content = '---\ntitle: "T"\n---\n\nLonesome paragraph.'

    diff = detect_changes(content, _get_old(_chapter([])), lambda _chapter_id, title: created)

    assert diff.chapter_id == "c-fresh"
    assert diff.title == "T"
    assert diff.front_id is None
    assert diff.created is True
    assert diff.new == [NewParagraph(text="Lonesome paragraph.")]


def test_front_matter_act_is_carried_on_diff():
    old = _chapter([("par-1", ["One."])])
    diff = detect_changes(
        _front_matter_with_act("Act II") + _span("par-1", "One."),
        _get_old(old),
        _no_create,
    )

    assert diff.act == "Act II"


def test_missing_front_matter_act_defaults_empty():
    old = _chapter([("par-1", ["One."])])
    diff = detect_changes(_front_matter() + _span("par-1", "One."), _get_old(old), _no_create)

    assert diff.act == ""


def test_changed_paragraph_survives_act_bearing_front_matter():
    old = _chapter([("par-1", ["First.", "Second."])])
    body = _span("par-1", "First changed.", "Second.")

    diff = detect_changes(_front_matter_with_act("Act III") + body, _get_old(old), _no_create)

    assert diff.act == "Act III"
    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First changed.\nSecond.")]


def test_front_matter_id_is_used_to_lookup_the_old_chapter():
    old = _chapter([("par-1", ["First."])])
    lookups: list[str] = []

    def get_chapter(chapter_id: str) -> Chapter | None:
        lookups.append(chapter_id)
        return old

    diff = detect_changes(_front_matter() + _span("par-1", "First."), get_chapter, _no_create)

    assert lookups == ["c-1"]
    assert diff.chapter_id == "c-1"
    assert diff.title == "T"
    assert diff.front_id == "c-1"
    assert diff.created is False
    assert not diff


def test_front_matter_id_with_no_kg_chapter_creates_with_that_id():
    created_ids: list[str | None] = []
    created_titles: list[str] = []

    def create_chapter(chapter_id: str | None, title: str) -> Chapter:
        created_ids.append(chapter_id)
        created_titles.append(title)
        return Chapter(id=chapter_id or "generated")

    diff = detect_changes(
        _front_matter("c-9") + _span("par-1", "One."),
        lambda _chapter_id: None,
        create_chapter,
    )

    assert created_ids == ["c-9"]
    assert created_titles == ["T"]
    assert diff.chapter_id == "c-9"
    assert diff.title == "T"
    assert diff.front_id == "c-9"
    assert diff.created is True
    assert diff.new == [NewParagraph(text="One.")]


def test_consecutive_new_paragraphs_share_the_anchor():
    old = _chapter([("par-1", ["Known."])])
    body = _span("par-1", "Known.") + "\n\n" + "Brand new A.\n\n" + "Brand new B."

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [
        NewParagraph(text="Brand new A.", after_id="par-1"),
        NewParagraph(text="Brand new B.", after_id="par-1"),
    ]
    assert not diff.changed
    assert not diff.deleted


def test_leading_new_paragraphs_are_at_start():
    old = _chapter([("par-1", ["Known."])])
    body = "Brand new A.\n\nBrand new B.\n\n" + _span("par-1", "Known.")

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [
        NewParagraph(text="Brand new A.", at_start=True),
        NewParagraph(text="Brand new B.", at_start=True),
    ]
    assert not diff.changed
    assert not diff.deleted


def test_new_paragraph_after_changed_uses_its_id():
    old = _chapter([("par-1", ["Old one. "])])
    body = _span("par-1", "New one.") + "\n\nBrand new."

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="New one.")]
    assert diff.new == [NewParagraph(text="Brand new.", after_id="par-1")]


def test_new_paragraph_after_unchanged_uses_its_id():
    old = _chapter([("par-1", ["Known."])])
    body = "Brand new.\n\n" + _span("par-1", "Known.") + "\n\nAlso new."

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [
        NewParagraph(text="Brand new.", at_start=True),
        NewParagraph(text="Also new.", after_id="par-1"),
    ]


def test_front_matter_title_wins_over_fallback():
    created = Chapter(id="c-fresh")
    content = '---\ntitle: "FM Title"\n---\n\nLonesome paragraph.'
    res: list[str] = []

    def create_chapter(_chapter_id: str | None, title: str) -> Chapter:
        res.append(title)
        return created

    diff = detect_changes(content, _get_old(_chapter([])), create_chapter, title_fallback="Fallback")

    assert res == ["FM Title"]
    assert diff.title == "FM Title"


def test_front_matter_without_title_uses_fallback():
    created = Chapter(id="c-fresh")
    content = '---\nid: "c-9"\n---\n\nLonesome paragraph.'
    res: list[str] = []

    def create_chapter(_chapter_id: str | None, title: str) -> Chapter:
        res.append(title)
        return created

    diff = detect_changes(content, lambda _chapter_id: None, create_chapter, title_fallback="Fallback")

    assert res == ["Fallback"]
    assert diff.title == "Fallback"


def test_missing_closing_front_matter_raises():
    old = _chapter([("par-1", ["First. "])])
    content = '---\nid: "c-1"\n' + _span("par-1", "First.")

    with pytest.raises(ChapterMismatchError):
        detect_changes(content, _get_old(old), _no_create)


def test_single_newline_mode_splits_lines_into_paragraphs():
    old = Chapter(id="c-1")
    body = "First paragraph with one sentence after another. Second sentence.\nSecond paragraph only."

    diff = detect_changes(
        _front_matter() + body,
        _get_old(old),
        _no_create,
        single_newline_paragraphs=True,
    )

    assert diff.new == [
        NewParagraph(text="First paragraph with one sentence after another. Second sentence."),
        NewParagraph(text="Second paragraph only."),
    ]


def test_single_newline_mode_keeps_span_regions_intact():
    old = _chapter([("par-1", ["First sentence.\n", "Second sentence."])])
    body = _span("par-1", "First sentence.", "Second sentence.")

    diff = detect_changes(
        _front_matter() + body,
        _get_old(old),
        _no_create,
        single_newline_paragraphs=True,
    )

    assert not diff.changed
    assert not diff.new
    assert not diff.deleted


def test_single_newline_mode_span_wrapped_new_paragraph_keeps_clean_text():
    old = Chapter(id="c-1")
    body = _span("par-9", "First line.", "Second.") + "\nLoose second paragraph."

    diff = detect_changes(
        _front_matter() + body,
        _get_old(old),
        _no_create,
        single_newline_paragraphs=True,
    )

    assert diff.new == [
        NewParagraph(text="First line.\nSecond."),
        NewParagraph(text="Loose second paragraph."),
    ]


def test_default_mode_does_not_split_on_single_newlines():
    old = Chapter(id="c-1")
    body = "One line.\nSecond line belonging to the same paragraph."

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [NewParagraph(text="One line.\nSecond line belonging to the same paragraph.")]


def test_a_character_name_span_is_not_a_change():
    old = _chapter([("par-1", ["Jael waited."])])
    body = '<span data-par-id="par-1">\n<span character="Jael">Jael</span> waited.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert not diff


def test_a_name_span_between_formatting_spans_keeps_one_formatting_run():
    old = _chapter([])
    body = (
        '<span data-par-id="par-9">\n'
        '<span style="font-weight: bold">Hello </span>'
        '<span character="Jael"><span style="font-weight: bold">Jael</span></span>'
        '<span style="font-weight: bold"> there</span>.\n</span>'
    )

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.new == [NewParagraph(text="Hello Jael there.", after_id=None, format_runs=[FormatRun(0, 16, weight=Weight.BOLD)])]


def test_a_speakers_only_change_marks_the_paragraph_changed():
    old = _chapter([("par-1", ["First sentence."])])
    old.paragraphs[0].manual_speakers = ["1:Mary@3fa2"]
    body = '<span data-par-id="par-1" data-speakers="1:John@3fa2">\nFirst sentence.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First sentence.", manual_speakers=["1:John@3fa2"])]


def test_removing_the_speakers_marks_the_paragraph_changed():
    old = _chapter([("par-1", ["First sentence."])])
    old.paragraphs[0].manual_speakers = ["1:Mary@3fa2"]
    body = '<span data-par-id="par-1">\nFirst sentence.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed == [ChangedParagraph(par_id="par-1", text="First sentence.")]


def test_the_same_speakers_leave_the_paragraph_unchanged():
    old = _chapter([("par-1", ["First sentence."])])
    old.paragraphs[0].manual_speakers = ["1:Mary@3fa2"]
    body = '<span data-par-id="par-1" data-speakers="1:Mary@3fa2">\nFirst sentence.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert not diff.changed


def test_a_new_paragraph_carries_its_speakers():
    old = _chapter([("par-1", ["First sentence."])])
    body = (
        '<span data-par-id="par-1">\nFirst sentence.\n</span>\n\n'
        '<span data-par-id="par-9" data-speakers="1:~Mary &amp; Co@3fa2">\n"Hi."\n</span>'
    )

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert [paragraph.manual_speakers for paragraph in diff.new] == [["1:~Mary & Co@3fa2"]]


def test_speaker_spans_are_not_text_or_a_change():
    old = _chapter([("par-1", ['"Hi," she said.'])])
    body = '<span data-par-id="par-1">\n"<span speaker="Mary" utterance="u-1">Hi,</span>" she said.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert not diff.changed and not diff.new


def test_whitespace_closing_a_line_inside_a_speaker_span_is_not_a_change():
    old = _chapter([("par-1", ["\u201cWait.\u00a0", "Not yet.\u201d"])])
    quoted = '<span speaker="Mary" utterance="u-1">{}</span>'
    body = _span("par-1", "\u201c" + quoted.format("Wait.\u00a0"), quoted.format("Not yet.") + "\u201d")

    assert not detect_changes(_front_matter() + body, _get_old(old), _no_create)


def test_whitespace_inside_a_line_is_still_a_change():
    old = _chapter([("par-1", ["Not yet."])])

    diff = detect_changes(_front_matter() + _span("par-1", "Not\u00a0yet."), _get_old(old), _no_create)

    assert [changed.text for changed in diff.changed] == ["Not\u00a0yet."]


def test_an_unchanged_underlined_italic_word_is_not_a_change():
    old = _chapter([("par-1", ["Vay!"])])
    old.paragraphs[0].sentences[0].tokens.extend([Token(text="Vay!", style=Style.ITALIC, decoration=Decoration.UNDERLINE)])
    body = _span("par-1", '<span style="font-style: italic; text-decoration: underline">Vay!</span>')

    assert not detect_changes(_front_matter() + body, _get_old(old), _no_create)


def test_an_explicit_no_decoration_reads_as_none():
    old = _chapter([("par-1", ["Hello wide world."])])
    body = '<span data-par-id="par-1">\nHello <span style="text-decoration: none">wide </span>world.\n</span>'

    diff = detect_changes(_front_matter() + body, _get_old(old), _no_create)

    assert diff.changed[0].format_runs == [FormatRun(6, 11, decoration=Decoration.NONE)]


def test_whitespace_ending_a_formatted_line_is_not_a_change():
    """The whitespace also shifts the formatting of every later line."""
    old = _chapter([("par-1", ["Vay!", "Five cattle!"])])
    old.paragraphs[0].sentences[0].tokens.extend([Token(text="Vay!", style=Style.ITALIC)])
    old.paragraphs[0].sentences[1].tokens.extend([Token(text="Five", trailing_ws=" "), Token(text="cattle!", weight=Weight.BOLD)])
    body = _span("par-1", '<span style="font-style: italic">Vay! </span>', 'Five <span style="font-weight: bold">cattle!</span>')

    assert not detect_changes(_front_matter() + body, _get_old(old), _no_create)


def test_changed_formatting_is_still_a_change_when_a_line_ends_in_whitespace():
    old = _chapter([("par-1", ["Vay!"])])
    old.paragraphs[0].sentences[0].tokens.extend([Token(text="Vay!", style=Style.ITALIC)])

    diff = detect_changes(_front_matter() + _span("par-1", '<span style="font-weight: bold">Vay! </span>'), _get_old(old), _no_create)

    assert [changed.par_id for changed in diff.changed] == ["par-1"]


class TestSceneBreaks:
    _OLD = [("p-1", ["One."]), ("p-2", ["Two."])]

    def _diff(self, body: str, old: Chapter | None = None):
        old = old or _chapter(self._OLD)
        return detect_changes(_front_matter() + body, _get_old(old), _no_create)

    @pytest.mark.parametrize("marker", ["---", "***", "___", "* * *", "-----"])
    def test_a_typed_rule_between_paragraphs_is_a_new_break(self, marker: str) -> None:
        diff = self._diff(f"{_span('p-1', 'One.')}\n\n{marker}\n\n{_span('p-2', 'Two.')}")

        (placed,) = diff.scene_breaks
        assert placed.before_id == "p-2"
        assert placed.scene_id
        assert diff.scene_breaks_changed
        assert not diff.changed and not diff.new and not diff.deleted
        assert diff

    def test_a_written_break_keeps_its_id(self) -> None:
        diff = self._diff(f'{_span("p-1", "One.")}\n\n<hr data-scene-id="s-1">\n\n{_span("p-2", "Two.")}')

        assert [(placed.scene_id, placed.before_id) for placed in diff.scene_breaks] == [("s-1", "p-2")]

    def test_a_break_the_chapter_already_has_is_no_change(self) -> None:
        old = _chapter(self._OLD)
        old.scene_breaks = [SceneBreak(id="s-1", before_paragraph_id="p-2")]

        diff = self._diff(f'{_span("p-1", "One.")}\n\n<hr data-scene-id="s-1">\n\n{_span("p-2", "Two.")}', old)

        assert not diff.scene_breaks_changed
        assert not diff

    def test_a_removed_break_is_a_change(self) -> None:
        old = _chapter(self._OLD)
        old.scene_breaks = [SceneBreak(id="s-1", before_paragraph_id="p-2")]

        diff = self._diff(f'{_span("p-1", "One.")}\n\n{_span("p-2", "Two.")}', old)

        assert not diff.scene_breaks
        assert diff.scene_breaks_changed

    def test_a_break_moved_to_another_paragraph_is_a_change(self) -> None:
        old = _chapter([*self._OLD, ("p-3", ["Three."])])
        old.scene_breaks = [SceneBreak(id="s-1", before_paragraph_id="p-2")]

        body = f'{_span("p-1", "One.")}\n\n{_span("p-2", "Two.")}\n\n<hr data-scene-id="s-1">\n\n{_span("p-3", "Three.")}'
        diff = self._diff(body, old)

        assert [(placed.scene_id, placed.before_id) for placed in diff.scene_breaks] == [("s-1", "p-3")]
        assert diff.scene_breaks_changed

    def test_a_break_before_a_new_paragraph_names_it_by_its_place_among_the_new(self) -> None:
        diff = self._diff(f'{_span("p-1", "One.")}\n\nFresh.\n\n---\n\nAlso fresh.\n\n{_span("p-2", "Two.")}')

        (placed,) = diff.scene_breaks
        assert (placed.before_id, placed.before_new) == (None, 1)
        assert [new.text for new in diff.new] == ["Fresh.", "Also fresh."]

    def test_a_rule_inside_a_paragraph_splits_it(self) -> None:
        diff = self._diff(f'{_span("p-1", "One.", "---", "Later.")}\n\n{_span("p-2", "Two.")}')

        assert not diff.changed
        assert diff.new == [NewParagraph("Later.", after_id="p-1", at_start=False)]
        (placed,) = diff.scene_breaks
        assert placed.before_new == 0

    def test_the_paragraph_split_off_keeps_the_layout_but_not_the_speaker_corrections(self) -> None:
        quoted = (
            '<span data-par-id="p-1" data-speakers="1:Mary@3fa2" data-layout-kind="quoted" data-layout-variant="reading">'
            "\nOne.\n***\nLater.\n</span>"
        )

        diff = self._diff(f'{quoted}\n\n{_span("p-2", "Two.")}')

        assert [(new.text, new.layout_kind, new.layout_variant, new.manual_speakers) for new in diff.new] == [
            ("Later.", "quoted", "reading", [])
        ]
        assert [changed.manual_speakers for changed in diff.changed] == [["1:Mary@3fa2"]]

    def test_a_break_at_the_start_or_end_of_the_chapter_is_dropped(self) -> None:
        diff = self._diff(f'***\n\n{_span("p-1", "One.")}\n\n{_span("p-2", "Two.")}\n\n---')

        assert not diff.scene_breaks
        assert not diff

    def test_breaks_in_a_row_are_one_break(self) -> None:
        body = f'{_span("p-1", "One.")}\n\n<hr data-scene-id="s-1">\n\n---\n\n<hr data-scene-id="s-2">\n\n{_span("p-2", "Two.")}'

        diff = self._diff(body)

        assert [(placed.scene_id, placed.before_id) for placed in diff.scene_breaks] == [("s-1", "p-2")]

    def test_the_front_matter_fence_is_not_a_break(self) -> None:
        diff = self._diff(f'{_span("p-1", "One.")}\n\n{_span("p-2", "Two.")}')

        assert not diff.scene_breaks
        assert not diff

    def test_a_rule_is_a_break_when_every_line_is_a_paragraph(self) -> None:
        old = _chapter(self._OLD)
        diff = detect_changes(
            _front_matter() + f'{_span("p-1", "One.")}\n---\n{_span("p-2", "Two.")}',
            _get_old(old),
            _no_create,
            single_newline_paragraphs=True,
        )

        assert [placed.before_id for placed in diff.scene_breaks] == ["p-2"]
