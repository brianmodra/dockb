from typing import Any

import pytest

from dockb.exceptions import UnreadableChapterError
from dockb.export.contact import ContactDetails
from dockb.export.plan import (
    PAGE_NUMBER,
    BookDetails,
    ExportPlan,
    Heading,
    PlannedChapter,
    SceneBreak,
    StyledParagraph,
    TextRun,
    default_header_name,
    plan_export,
    plan_title_page,
)
from dockb.export.template_settings import TemplateSettings

BOOK = BookDetails(title="Linchpin", byline="Ann van der Berg")


def chapter(body: str, title: str = "Setup 8", number: int | None = 6, front_matter: str = "id: c1\ntitle: Setup 8\n") -> PlannedChapter:
    return PlannedChapter(title=title, number=number, markdown=f"---\n{front_matter}---\n\n{body}")


def plan(*bodies: str, book: BookDetails = BOOK, **settings: Any) -> ExportPlan:
    return plan_export(book, [chapter(body) for body in bodies], TemplateSettings.model_validate(settings))


def paragraph(text: str, attributes: str = "") -> str:
    return f'<span data-par-id="p"{attributes}>\n{text}\n</span>'


def only_paragraph(words: str, /, **settings: Any) -> StyledParagraph:
    [_, block] = plan(paragraph(words), **settings).blocks
    assert isinstance(block, StyledParagraph)
    return block


def text_of(block: object) -> str:
    assert isinstance(block, StyledParagraph)
    return "".join(run.text for run in block.runs)


# ---------------------------------------------------------------- blocks and styles


def test_each_chapter_is_its_heading_and_then_its_paragraphs() -> None:
    chapters = [chapter("One.", "Prologue 0", None), chapter("Two.\n\nThree.", "Setup 8", 6)]

    blocks = plan_export(BOOK, chapters, TemplateSettings()).blocks

    assert [block.lines if isinstance(block, Heading) else text_of(block) for block in blocks] == [
        ("Prologue",),
        "One.",
        ("Chapter Six",),
        "Two.",
        "Three.",
    ]


def test_paragraphs_take_the_style_of_their_layout_and_place() -> None:
    reading = ' data-layout-kind="quoted" data-layout-variant="reading"'
    body = "\n\n".join(
        [
            paragraph("First."),
            paragraph("Second."),
            paragraph("Letter.", reading),
            paragraph("Note.", reading.replace("reading", "writing")),
            paragraph("After a quote."),
            "***",
            paragraph("After a break."),
            '<hr data-scene-id="s1">',
            paragraph("Quote after a break.", reading),
            paragraph("After that quote."),
        ]
    )

    [heading, *rest] = plan(body).blocks

    assert isinstance(heading, Heading)
    assert [block.style if isinstance(block, StyledParagraph) else block for block in rest] == [
        "first_paragraph",
        "body",
        "reading_quote",
        "writing_quote",
        "body",
        SceneBreak("#"),
        "first_paragraph",
        SceneBreak("#"),
        "reading_quote",
        "body",
    ]


def test_a_quote_that_opens_a_chapter_keeps_its_style_and_the_next_paragraph_is_ordinary() -> None:
    body = paragraph("Letter.", ' data-layout-kind="quoted" data-layout-variant="reading"') + "\n\n" + paragraph("Then.")
    assert [block.style for block in plan(body).blocks[1:]] == ["reading_quote", "body"]  # type: ignore[union-attr]


def test_a_scene_break_prints_the_templates_marker() -> None:
    [_, _, scene_break, _] = plan("One.\n\n---\n\nTwo.", text={"scene_break_marker": ""}).blocks
    assert scene_break == SceneBreak("")


def test_an_empty_chapter_is_only_its_heading() -> None:
    assert plan("").blocks == (Heading(("Chapter Six",)),)


# ---------------------------------------------------------------- text


def test_sentence_lines_are_joined_by_a_space_and_a_backslash_breaks_the_line() -> None:
    assert text_of(only_paragraph("One.\nTwo.  \nThree,\\\nfour. \\\nFive.")) == "One. Two. Three,\nfour.\nFive."


def test_a_backslash_that_ends_a_paragraph_is_dropped() -> None:
    assert text_of(only_paragraph("One.\\")) == "One."


def test_a_backslash_inside_a_line_is_kept() -> None:
    assert text_of(only_paragraph("a\\b")) == "a\\b"


def test_marks_and_entities_leave_only_the_words() -> None:
    text = '<span speaker="Mary" utterance="u1">“Go, <span character="Tom &amp; Co">Tom</span>,”</span> she said &lt;loudly&gt; &amp; left.'
    [_, block] = plan(paragraph(text, ' data-mentions="Tom" data-speakers="1:Mary@3fa2"')).blocks
    assert text_of(block) == "“Go, Tom,” she said <loudly> & left."


def test_quote_marks_dashes_and_apostrophes_are_kept_as_typed() -> None:
    text = '"Well" -- ”odd“ — it\'s ‘fine’…'
    assert text_of(only_paragraph(text)) == text


def test_control_characters_are_removed_and_a_tab_is_kept() -> None:
    assert text_of(only_paragraph("a\x07b\x0b\tc\ufffed")) == "ab\tcd"


def test_dialogue_is_converted_from_the_kind_the_document_uses() -> None:
    text = "'I don't,' she said."
    book = BookDetails(title="T", byline="A", dialogue_quotes="single")
    [_, block] = plan(paragraph(text), book=book, text={"dialogue_quotes": "double"}).blocks
    assert text_of(block) == '"I don\'t," she said.'


# ---------------------------------------------------------------- inline formatting


def styled(style: str, text: str) -> str:
    return f'<span style="{style}">{text}</span>'


def test_bold_italic_and_underline_are_kept() -> None:
    text = f"A {styled('font-weight: bold', 'bold')} {styled('font-style: italic; text-decoration: underline', 'both')} end."

    assert only_paragraph(text).runs == (
        TextRun("A "),
        TextRun("bold", bold=True),
        TextRun(" "),
        TextRun("both", italic=True, underline=True),
        TextRun(" end."),
    )


def test_normal_formatting_overrides_the_style_and_unset_formatting_follows_it() -> None:
    text = styled("font-weight: normal; font-style: normal; text-decoration: none", "plain")
    assert only_paragraph(text).runs == (TextRun("plain", bold=False, italic=False, underline=False),)


def test_formatting_inside_other_formatting_keeps_both() -> None:
    text = styled("font-weight: bold", f"a {styled('font-style: italic', 'b')} c")
    assert only_paragraph(text).runs == (
        TextRun("a ", bold=True),
        TextRun("b", bold=True, italic=True),
        TextRun(" c", bold=True),
    )


def test_formatting_stays_on_its_words_when_lines_are_joined_and_characters_removed() -> None:
    text = "One.  \nT\x07wo " + styled("font-weight: bold", "bo\\\nld") + "."
    assert only_paragraph(text).runs == (TextRun("One. Two "), TextRun("bo\nld", bold=True), TextRun("."))


def test_monospace_and_sizes_are_dropped_unless_the_template_keeps_them() -> None:
    text = f"{styled('font-family: monospace; font-size: 1.5em', 'big')} end."

    assert only_paragraph(text).runs == (TextRun("big end."),)
    kept = only_paragraph(text, text={"keep_monospace": True, "keep_sizes": True, "monospace_font": "Consolas"})
    assert kept.runs == (TextRun("big", font="Consolas", size_pt=18), TextRun(" end."))


def test_a_size_is_relative_to_the_paragraphs_own_style() -> None:
    kept = only_paragraph(styled("font-size: 2em", "big"), text={"keep_sizes": True}, first_paragraph={"size_pt": 10})
    assert kept.runs == (TextRun("big", size_pt=20),)


# ---------------------------------------------------------------- drop caps

DROP_CAP = {"drop_cap": {"position": "paragraph"}}


@pytest.mark.parametrize(
    ("text", "enlarged"),
    [
        ("The night.", "T"),
        ("“The night,” she said.", "“T"),
        ("'Tis late.", "'T"),
        ("“‘Go’ is what he said.”", "“‘G"),
        ("7 days.", "7"),
        ("É vero.", "É"),
        ("E\u0301 vero.", "E\u0301"),
        ("… and then.", ""),
        ("“… and then.”", ""),
        ("— Yes.", ""),
        ("“", ""),
    ],
)
def test_the_letter_is_enlarged_with_the_quote_marks_before_it(text: str, enlarged: str) -> None:
    block = only_paragraph(text, **DROP_CAP)
    assert text_of(block)[: block.drop_cap_length] == enlarged


def test_only_the_paragraph_after_a_chapter_heading_has_a_drop_cap() -> None:
    [_, first, second, _, after_break] = plan("One.\n\nTwo.\n\n***\n\nThree.", **DROP_CAP).blocks
    assert [block.drop_cap_length for block in (first, second, after_break)] == [1, 0, 0]  # type: ignore[union-attr]


def test_every_chapter_has_its_own_drop_cap() -> None:
    blocks = plan("One.", "Two.", **DROP_CAP).blocks
    assert [block.drop_cap_length for block in blocks if isinstance(block, StyledParagraph)] == [1, 1]


def test_a_quote_has_no_drop_cap_and_neither_has_the_paragraph_after_it() -> None:
    body = paragraph("Letter.", ' data-layout-kind="quoted" data-layout-variant="reading"') + "\n\n" + paragraph("Then.")
    assert [block.drop_cap_length for block in plan(body, **DROP_CAP).blocks[1:]] == [0, 0]  # type: ignore[union-attr]


def test_there_is_no_drop_cap_unless_the_template_asks_for_one() -> None:
    assert only_paragraph("The night.").drop_cap_length == 0


# ---------------------------------------------------------------- running header


def header(book: BookDetails = BOOK, **settings: Any) -> tuple[object, ...] | None:
    return plan("One.", book=book, running_header=settings).running_header


def test_the_header_shows_the_last_word_of_the_byline_the_title_in_capitals_and_the_page() -> None:
    assert header() == ("Berg / LINCHPIN / ", PAGE_NUMBER)


def test_the_header_uses_the_documents_own_header_name() -> None:
    book = BookDetails(title="Linchpin", byline="Ann van der Berg", header_name="van der Berg")
    assert header(book, text="{page} {title} {name}") == (PAGE_NUMBER, " Linchpin van der Berg")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{name} / {TITLE} / {page}", ("LINCHPIN / ", PAGE_NUMBER)),
        ("{TITLE} / {name} / {page}", ("LINCHPIN / ", PAGE_NUMBER)),
        ("{page} / {name}", (PAGE_NUMBER,)),
        ("Draft {name}", ("Draft ",)),
        ("{name}", None),
    ],
)
def test_a_missing_name_takes_its_separator_with_it(text: str, expected: tuple[object, ...] | None) -> None:
    assert header(BookDetails(title="Linchpin", byline=" "), text=text) == expected


def test_the_header_can_be_turned_off_or_left_empty() -> None:
    assert header(enabled=False) is None
    assert header(text="") is None


def test_braces_in_a_title_are_not_placeholders() -> None:
    assert header(BookDetails(title="{page}", byline="A"), text="{title}") == ("{page}",)


@pytest.mark.parametrize(("byline", "name"), [("Ann van der Berg", "Berg"), ("Prince", "Prince"), ("", ""), ("  ", "")])
def test_the_default_header_name_is_the_last_word_of_the_byline(byline: str, name: str) -> None:
    assert default_header_name(byline) == name


# ---------------------------------------------------------------- title page

CONTACT = ContactDetails(legal_name="Ann Berg", address="1 Road\n\n Town ", email="ann@example.com", phone="555")


def title_page(words: int = 95432, /, contact: ContactDetails = CONTACT, book: BookDetails = BOOK, **settings: Any) -> Any:
    return plan_title_page(book, contact, words, TemplateSettings.model_validate({"title_page": settings}))


def test_the_title_page_holds_the_contact_details_count_title_and_byline() -> None:
    page = title_page()
    assert page.contact_lines == ("Ann Berg", "1 Road", "Town", "ann@example.com", "555")
    assert (page.word_count, page.title, page.byline) == ("about 95,000 words", "LINCHPIN", "by Ann van der Berg")


@pytest.mark.parametrize(
    ("count", "setting", "expected"),
    [
        (95432, "nearest_100", "about 95,400 words"),
        (95500, "nearest_1000", "about 96,000 words"),
        (95432, "exact", "95,432 words"),
        (499, "nearest_1000", "499 words"),
        (500, "nearest_1000", "about 1,000 words"),
        (49, "nearest_100", "49 words"),
        (1, "exact", "1 word"),
        (0, "nearest_100", "0 words"),
        (95432, "none", None),
    ],
)
def test_the_word_count_is_rounded_as_the_template_says(count: int, setting: str, expected: str | None) -> None:
    assert title_page(count, word_count=setting).word_count == expected


def test_empty_details_leave_no_lines() -> None:
    page = title_page(contact=ContactDetails(phone="555"), book=BookDetails(title="Linchpin", byline=" "))
    assert (page.contact_lines, page.byline) == (("555",), None)


def test_contact_details_can_be_left_off_and_the_page_turned_off() -> None:
    assert not title_page(contact_details=False).contact_lines
    assert title_page(enabled=False) is None


def test_an_export_has_no_title_page_unless_it_is_given_one() -> None:
    page = title_page()
    assert plan("One.").title_page is None
    assert plan_export(BOOK, [chapter("One.")], TemplateSettings(), title_page=page).title_page is page


# ---------------------------------------------------------------- chapters that cannot be read


@pytest.mark.parametrize(
    "markdown",
    [
        "---\nid: c1\n",
        "---\nid: [\n---\n",
        '---\nid: c1\n---\n\n<span data-par-id="p" data-layout-kind="sideways">\nOne.\n</span>\n',
    ],
)
def test_a_chapter_that_cannot_be_read_stops_the_export_and_is_named(markdown: str) -> None:
    chapters = [chapter("One."), PlannedChapter(title="Finale 9", number=7, markdown=markdown)]
    with pytest.raises(UnreadableChapterError, match="Finale 9"):
        plan_export(BOOK, chapters, TemplateSettings())
