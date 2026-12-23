import io
from dataclasses import replace
from typing import Any
from zipfile import ZipFile

import pytest
from docx import Document
from docx.document import Document as WordDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from docx.styles.style import ParagraphStyle
from docx.text.paragraph import Paragraph

from dockb.export.plan import PAGE_NUMBER, Block, ExportPlan, Heading, SceneBreak, StyledParagraph, TextRun, TitlePage
from dockb.export.template_settings import TemplateSettings
from dockb.export.word_writer import WordProperties, write_word

HEADING = Heading(("Chapter One",))
FIRST = StyledParagraph("first_paragraph", (TextRun("The night was long."),))
TITLE_PAGE = TitlePage(("Ann Berg", "1 Road"), "about 95,000 words", "LINCHPIN", "by Ann Berg")
HEADER = ("Berg / LINCHPIN / ", PAGE_NUMBER)


def write(
    *blocks: Block, title_page: TitlePage | None = None, running_header: tuple[Any, ...] | None = None, **settings: Any
) -> WordDocument:
    plan = ExportPlan(TemplateSettings.model_validate(settings), title_page, running_header, blocks or (HEADING, FIRST))
    return Document(io.BytesIO(write_word(plan, WordProperties(title="Linchpin", author="Ann Berg"))))


def style_of(document: WordDocument, name: str) -> ParagraphStyle:
    style = document.styles[name]
    assert isinstance(style, ParagraphStyle)
    return style


def attribute(paragraph: Paragraph, tag: str, name: str) -> str | None:
    [element] = paragraph._p.iter(qn(tag))
    return element.get(qn(name))


# ---------------------------------------------------------------- page


def test_the_page_has_the_templates_paper_and_margins() -> None:
    [section] = write(page={"paper": "us_letter", "margin_left_mm": 30, "margin_top_mm": 20}).sections

    assert (section.page_width, section.page_height) == (pytest.approx(Mm(215.9), abs=700), pytest.approx(Mm(279.4), abs=700))
    assert (section.left_margin, section.top_margin) == (pytest.approx(Mm(30), abs=700), pytest.approx(Mm(20), abs=700))
    assert section.gutter == 0


# ---------------------------------------------------------------- styles


def test_every_kind_of_text_is_a_named_style() -> None:
    kinds = ("body", "first_paragraph", "reading_quote", "writing_quote")
    blocks = [HEADING, *(StyledParagraph(kind, (TextRun("Text."),)) for kind in kinds), SceneBreak("#")]  # type: ignore[arg-type]

    assert [(paragraph.style.name if paragraph.style else None, paragraph.text) for paragraph in write(*blocks).paragraphs] == [
        ("Heading 1", "Chapter One"),
        ("Body Text", "Text."),
        ("First Paragraph", "Text."),
        ("Reading Quote", "Text."),
        ("Writing Quote", "Text."),
        ("Scene Break", "#"),
    ]


@pytest.mark.parametrize(
    ("setting", "name"),
    [
        ("body", "Body Text"),
        ("first_paragraph", "First Paragraph"),
        ("reading_quote", "Reading Quote"),
        ("writing_quote", "Writing Quote"),
        ("chapter_heading_style", "Heading 1"),
        ("scene_break_style", "Scene Break"),
    ],
)
def test_the_templates_settings_are_on_the_style(setting: str, name: str) -> None:
    look = {
        "font": "Garamond",
        "size_pt": 11.5,
        "bold": True,
        "italic": True,
        "underline": True,
        "alignment": "justify",
        "first_line_indent_mm": 5,
        "left_indent_mm": 10,
        "right_indent_mm": 15,
        "space_before_pt": 3,
        "space_after_pt": 4,
    }
    style = style_of(write(line_spacing={"kind": "exact", "value": 20}, **{setting: look}), name)

    assert (style.font.name, style.font.size, style.font.bold, style.font.italic, style.font.underline) == (
        "Garamond",
        Pt(11.5),
        True,
        True,
        True,
    )
    form = style.paragraph_format
    assert (form.alignment, form.line_spacing_rule, form.line_spacing) == (WD_ALIGN_PARAGRAPH.JUSTIFY, WD_LINE_SPACING.EXACTLY, Pt(20))
    indents = (form.first_line_indent, form.left_indent, form.right_indent)
    assert indents == (pytest.approx(Mm(5), abs=700), pytest.approx(Mm(10), abs=700), pytest.approx(Mm(15), abs=700))
    assert (form.space_before, form.space_after) == (Pt(3), Pt(4))


def test_a_heading_too_tall_for_an_exact_spacing_is_not_cut_off() -> None:
    document = write(line_spacing={"kind": "exact", "value": 15}, chapter_heading_style={"size_pt": 24})

    assert style_of(document, "Heading 1").paragraph_format.line_spacing == 1
    assert style_of(document, "Body Text").paragraph_format.line_spacing == Pt(15)


def test_a_style_says_what_it_is_not_so_that_words_own_look_cannot_show_through() -> None:
    style = style_of(write(), "Heading 1")

    assert (style.font.bold, style.font.italic, style.font.underline, style.font.color.rgb) == (False, False, False, None)
    assert style.paragraph_format.line_spacing == 2
    fonts = style.element.rPr.find(qn("w:rFonts"))
    assert {fonts.get(qn(f"w:{script}")) for script in ("ascii", "hAnsi", "cs", "eastAsia")} == {"Times New Roman"}
    assert not [name for name in fonts.attrib if "Theme" in name]


def test_the_heading_is_not_linked_to_words_own_coloured_heading() -> None:
    assert style_of(write(), "Heading 1").element.find(qn("w:link")) is None


def test_a_chapter_starts_on_a_new_page_only_if_the_template_says_so() -> None:
    assert style_of(write(), "Heading 1").paragraph_format.page_break_before is True
    assert style_of(write(page={"chapter_on_new_page": False}), "Heading 1").paragraph_format.page_break_before is False


def test_chapters_appear_in_words_navigation_pane() -> None:
    [level] = style_of(write(), "Heading 1").element.iter(qn("w:outlineLvl"))
    assert level.get(qn("w:val")) == "0"


def test_a_heading_stays_with_the_text_below_it() -> None:
    assert style_of(write(), "Heading 1").paragraph_format.keep_with_next is True


def test_two_heading_lines_are_one_heading() -> None:
    [paragraph] = write(Heading(("Chapter Six", "Setup"))).paragraphs
    assert paragraph.text == "Chapter Six\nSetup"


# ---------------------------------------------------------------- text


def test_only_the_writers_formatting_is_on_the_text() -> None:
    runs = (TextRun("a"), TextRun("b", bold=True, italic=False, underline=True), TextRun("c", font="Consolas", size_pt=18))
    [paragraph] = write(StyledParagraph("body", runs)).paragraphs

    plain, formatted, sized = paragraph.runs
    assert (plain.bold, plain.italic, plain.underline, plain.font.name, plain.font.size) == (None, None, None, None, None)
    assert (formatted.bold, formatted.italic, formatted.underline) == (True, False, True)
    assert (sized.font.name, sized.font.size) == ("Consolas", Pt(18))


def test_line_breaks_tabs_and_outer_spaces_survive() -> None:
    [paragraph] = write(StyledParagraph("body", (TextRun(" a\nb\tc "),))).paragraphs
    assert paragraph.text == " a\nb\tc "


def test_an_empty_scene_break_is_a_blank_line() -> None:
    [_, scene_break, _] = write(FIRST, SceneBreak(""), FIRST).paragraphs
    assert (scene_break.style.name if scene_break.style else None, scene_break.text) == ("Scene Break", "")


# ---------------------------------------------------------------- running header


def test_the_running_header_has_its_text_a_page_field_and_the_body_font() -> None:
    document = write(running_header=HEADER, body={"font": "Garamond", "size_pt": 11})
    [section] = document.sections
    [paragraph] = section.header.paragraphs

    assert paragraph.text.startswith("Berg / LINCHPIN / ")
    assert [element.text for element in paragraph._p.iter(qn("w:instrText"))] == ["PAGE"]
    assert paragraph.alignment == WD_ALIGN_PARAGRAPH.RIGHT
    assert (style_of(document, "Header").font.name, style_of(document, "Header").font.size) == ("Garamond", Pt(11))
    assert section.footer.is_linked_to_previous


def test_the_running_header_can_be_at_the_bottom() -> None:
    plan = ExportPlan(
        TemplateSettings.model_validate({"running_header": {"position": "bottom", "alignment": "center"}}), None, HEADER, (HEADING,)
    )
    [section] = Document(io.BytesIO(write_word(plan, WordProperties("T", "A")))).sections

    [paragraph] = section.footer.paragraphs
    assert (paragraph.text[:4], paragraph.alignment) == ("Berg", WD_ALIGN_PARAGRAPH.CENTER)
    assert section.header.is_linked_to_previous


def test_page_numbers_start_at_one_on_the_first_page_of_the_chapters() -> None:
    for title_page in (None, TITLE_PAGE):
        section = write(title_page=title_page, running_header=HEADER).sections[-1]
        assert section._sectPr.find(qn("w:pgNumType")).get(qn("w:start")) == "1"


# ---------------------------------------------------------------- title page


def test_the_title_page_is_a_section_of_its_own_without_a_running_header() -> None:
    document = write(title_page=TITLE_PAGE, running_header=HEADER)
    title_section, chapters = document.sections

    assert title_section.header.is_linked_to_previous
    assert not chapters.header.is_linked_to_previous
    assert (title_section.page_width, title_section.left_margin) == (chapters.page_width, chapters.left_margin)
    assert [paragraph.text for paragraph in document.paragraphs] == [
        "Ann Berg\tabout 95,000 words",
        "1 Road",
        "LINCHPIN",
        "by Ann Berg",
        "Chapter One",
        "The night was long.",
    ]


@pytest.mark.parametrize(
    ("page", "lines"),
    [
        (replace(TITLE_PAGE, contact_lines=()), ["\tabout 95,000 words", "LINCHPIN", "by Ann Berg"]),
        (replace(TITLE_PAGE, word_count=None), ["Ann Berg", "1 Road", "LINCHPIN", "by Ann Berg"]),
        (TitlePage((), None, "LINCHPIN", None), ["LINCHPIN"]),
    ],
)
def test_parts_left_out_of_the_title_page_leave_no_line(page: TitlePage, lines: list[str]) -> None:
    assert [paragraph.text for paragraph in write(title_page=page).paragraphs][: len(lines) + 1] == [*lines, "Chapter One"]


def test_the_title_page_can_stand_alone() -> None:
    plan = ExportPlan(TemplateSettings(), TITLE_PAGE, HEADER, ())
    document = Document(io.BytesIO(write_word(plan, WordProperties("T", "A"))))

    assert len(document.sections) == 1
    assert document.sections[0].header.is_linked_to_previous
    assert document.paragraphs[-1].text == "by Ann Berg"


def test_the_first_chapter_after_a_title_page_says_it_starts_a_page() -> None:
    document = write(HEADING, FIRST, HEADING, title_page=TITLE_PAGE, page={"chapter_on_new_page": False})
    breaks = [paragraph.paragraph_format.page_break_before for paragraph in document.paragraphs if paragraph.text == "Chapter One"]
    assert breaks == [True, None]


# ---------------------------------------------------------------- drop caps

CAPPED = StyledParagraph("first_paragraph", (TextRun("“T"), TextRun("he", bold=True), TextRun(" night.")), drop_cap_length=2)


def test_a_drop_cap_is_words_own_kind_in_a_named_style() -> None:
    document = write(HEADING, CAPPED, drop_cap={"position": "paragraph", "height_lines": 4, "gap_mm": 2})
    [_, letter, rest] = document.paragraphs

    assert (letter.style.name if letter.style else None, letter.text, rest.text) == ("Drop Cap", "“T", "he night.")
    assert attribute(letter, "w:framePr", "w:dropCap") == "drop"
    assert attribute(letter, "w:framePr", "w:lines") == "4"
    assert attribute(letter, "w:framePr", "w:hAnchor") == "text"
    assert attribute(letter, "w:framePr", "w:hSpace") == "113"


def test_a_drop_cap_in_the_margin_is_anchored_to_the_page() -> None:
    letter = write(HEADING, CAPPED, drop_cap={"position": "margin"}).paragraphs[1]
    assert (attribute(letter, "w:framePr", "w:dropCap"), attribute(letter, "w:framePr", "w:hAnchor")) == ("margin", "page")


def test_the_paragraph_with_a_drop_cap_has_no_first_line_indent() -> None:
    [_, _, rest, other] = write(HEADING, CAPPED, FIRST, drop_cap={"position": "paragraph"}).paragraphs
    assert rest.paragraph_format.first_line_indent == 0
    assert other.paragraph_format.first_line_indent is None


def test_the_letter_grows_with_its_lines_and_with_the_space_between_them() -> None:
    def size(lines: int, spacing: float) -> float:
        cap = {"position": "paragraph", "height_lines": lines}
        found = write(HEADING, CAPPED, drop_cap=cap, line_spacing={"kind": "multiple", "value": spacing}).paragraphs[1].runs[0].font.size
        assert found is not None
        return float(found.pt)

    assert 12 < size(2, 1) < size(3, 1) < size(3, 2)
    assert 36 < size(3, 1) < 70


def test_the_frame_is_as_high_as_the_lines_it_covers() -> None:
    spacing = {"kind": "exact", "value": 20}
    letter = write(HEADING, CAPPED, drop_cap={"position": "paragraph", "height_lines": 3}, line_spacing=spacing).paragraphs[1]
    assert letter.paragraph_format.line_spacing == Pt(60)


def test_the_letter_keeps_its_formatting_and_takes_the_drop_caps_font() -> None:
    block = StyledParagraph("first_paragraph", (TextRun("“"), TextRun("The", italic=True)), drop_cap_length=2)
    [_, letter, rest] = write(HEADING, block, drop_cap={"position": "paragraph", "font": "Garamond"}).paragraphs

    assert [(run.text, run.italic, run.font.name) for run in letter.runs] == [("“", None, "Garamond"), ("T", True, "Garamond")]
    assert [(run.text, run.italic, run.font.name) for run in rest.runs] == [("he", True, None)]


# ---------------------------------------------------------------- the file


def test_the_files_properties_name_the_book_and_not_the_library() -> None:
    properties = write().core_properties
    assert (properties.title, properties.author, properties.comments, properties.last_modified_by) == ("Linchpin", "Ann Berg", "", "")


def test_fonts_are_not_embedded() -> None:
    data = write_word(ExportPlan(TemplateSettings(), None, None, (HEADING,)), WordProperties("T", "A"))
    with ZipFile(io.BytesIO(data)) as archive:
        assert not [name for name in archive.namelist() if name.startswith("word/fonts/")]


def test_a_very_long_title_does_not_break_the_file_properties() -> None:
    plan = ExportPlan(TemplateSettings(), None, None, (HEADING,))
    document = Document(io.BytesIO(write_word(plan, WordProperties("T" * 400, "A" * 400))))
    assert document.core_properties.title == "T" * 255
