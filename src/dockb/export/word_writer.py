"""Turns an export plan into a Word file.

It knows styles, sections and fields, and nothing about chapters, acts or accounts.
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import cast

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.section import Section
from docx.shared import Mm, Pt
from docx.styles.style import ParagraphStyle as WordStyle
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from dockb.export.plan import ExportPlan, Heading, PageNumber, SceneBreak, StyledParagraph, TextRun, TitlePage
from dockb.export.template_settings import Alignment, LineSpacing, PageSettings, TemplateSettings, TextStyle

_HEADING = "Heading 1"
_SCENE_BREAK = "Scene Break"
_DROP_CAP = "Drop Cap"
_PARAGRAPH_STYLES = {
    "body": "Body Text",
    "first_paragraph": "First Paragraph",
    "reading_quote": "Reading Quote",
    "writing_quote": "Writing Quote",
}
_CONTACT = "Title Page Details"
_BOOK_TITLE = "Title Page Title"
_BYLINE = "Title Page Byline"
_RUNNING_HEADER = "Header"
_PAGE_NUMBER = "page number"

_ALIGNMENTS: dict[Alignment, WD_ALIGN_PARAGRAPH] = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}

_POINTS_PER_MM = 72 / 25.4
_TWIPS_PER_MM = 20 * _POINTS_PER_MM
_LONGEST_PROPERTY = 255
_LARGEST_WORD_FONT_PT = 1638

# Fonts are named and not read, so these stand for the measurements of an ordinary text font, as parts of its size.
_LINE_HEIGHT = 1.15
_CAPITAL_HEIGHT = 0.66
_DEPTH_BELOW_BASELINE = 0.22
# Word puts the baseline of an exactly spaced line this far down it.
_BASELINE_IN_EXACT_LINE = 0.8


@dataclass(frozen=True)
class WordProperties:
    """What the file says about itself in Word's **Info** panel."""

    title: str
    author: str


def write_word(plan: ExportPlan, properties: WordProperties) -> bytes:
    """The bytes of a ``.docx`` file holding *plan*."""
    document = Document()
    _set_properties(document, properties)
    _define_styles(document, plan.template)
    [section] = document.sections
    _set_page(section, plan.template.page)
    if plan.title_page is not None:
        _write_title_page(document, plan.title_page, plan.template)
        if plan.blocks:
            section = _start_chapters_section(document)
    if plan.blocks:
        _number_pages_from_one(section)
        if plan.running_header is not None:
            _write_running_header(section, plan.running_header, plan.template)
    _write_blocks(document, plan)
    file = io.BytesIO()
    document.save(file)
    return file.getvalue()


def _set_properties(document: WordDocument, properties: WordProperties) -> None:
    core = document.core_properties
    core.title = properties.title[:_LONGEST_PROPERTY]
    core.author = properties.author[:_LONGEST_PROPERTY]
    core.comments = ""
    core.last_modified_by = ""


# ---------------------------------------------------------------- styles


def _define_styles(document: WordDocument, template: TemplateSettings) -> None:
    spacing, single = template.line_spacing, LineSpacing(value=1)
    for setting, name in _PARAGRAPH_STYLES.items():
        _define_style(document, name, getattr(template, setting), spacing)
    heading_look = template.chapter_heading_style
    # Word cuts off the tops of letters that are taller than an exact line spacing.
    is_heading_cut_off = spacing.kind == "exact" and spacing.value < heading_look.size_pt * _LINE_HEIGHT
    heading = _define_style(document, _HEADING, heading_look, single if is_heading_cut_off else spacing)
    heading.paragraph_format.page_break_before = template.page.chapter_on_new_page
    heading.paragraph_format.keep_with_next = True
    _show_in_navigation_pane(heading)
    _define_style(document, _SCENE_BREAK, template.scene_break_style, spacing)
    _define_style(document, _DROP_CAP, template.first_paragraph.model_copy(update={"first_line_indent_mm": 0}), spacing)
    plain = TextStyle(font=template.body.font, size_pt=template.body.size_pt, first_line_indent_mm=0)
    _define_style(document, _CONTACT, plain, single)
    _define_style(document, _RUNNING_HEADER, plain.model_copy(update={"alignment": template.running_header.alignment}), single)
    centred = plain.model_copy(update={"alignment": "center"})
    _define_style(document, _BOOK_TITLE, centred, LineSpacing(value=2))
    _define_style(document, _BYLINE, centred, LineSpacing(value=2))
    document.styles.add_style(_PAGE_NUMBER, WD_STYLE_TYPE.CHARACTER)


def _define_style(document: WordDocument, name: str, look: TextStyle, spacing: LineSpacing) -> WordStyle:
    """Give the style *name* exactly this *look* and *spacing*, whatever Word's own style of that name looks like."""
    if name in document.styles:
        style = cast(WordStyle, document.styles[name])
        # Some programs give a paragraph the look of the character style it is linked to, which is Word's own look.
        for tag in ("w:pPr", "w:rPr", "w:link"):
            for properties in style.element.findall(qn(tag)):
                style.element.remove(properties)
    else:
        style = cast(WordStyle, document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH))
    style.hidden = False
    style.quick_style = True

    _set_font(style, look.font)
    style.font.size = Pt(look.size_pt)
    style.font.bold, style.font.italic, style.font.underline = look.bold, look.italic, look.underline

    form = style.paragraph_format
    form.alignment = _ALIGNMENTS[look.alignment]
    form.line_spacing = spacing.value if spacing.kind == "multiple" else Pt(spacing.value)
    form.first_line_indent = Mm(look.first_line_indent_mm)
    form.left_indent, form.right_indent = Mm(look.left_indent_mm), Mm(look.right_indent_mm)
    form.space_before, form.space_after = Pt(look.space_before_pt), Pt(look.space_after_pt)
    return style


def _show_in_navigation_pane(heading: WordStyle) -> None:
    level = OxmlElement("w:outlineLvl")
    level.set(qn("w:val"), "0")
    heading.element.get_or_add_pPr().append(level)


def _set_font(target: WordStyle | Run, name: str) -> None:
    """Name the font for every script, because Word picks the font of an accented or curly character by its script."""
    target.font.name = name
    fonts = target.element.find(f"{qn('w:rPr')}/{qn('w:rFonts')}")
    assert fonts is not None
    for script in ("w:cs", "w:eastAsia"):
        fonts.set(qn(script), name)


# ---------------------------------------------------------------- pages


def _set_page(section: Section, page: PageSettings) -> None:
    width, height = page.size_mm()
    section.page_width, section.page_height = Mm(width), Mm(height)
    section.top_margin, section.bottom_margin = Mm(page.margin_top_mm), Mm(page.margin_bottom_mm)
    section.left_margin, section.right_margin = Mm(page.margin_left_mm), Mm(page.margin_right_mm)
    section.header_distance, section.footer_distance = Mm(page.margin_top_mm / 2), Mm(page.margin_bottom_mm / 2)
    section.gutter = Mm(0)


def _number_pages_from_one(section: Section) -> None:
    numbering = OxmlElement("w:pgNumType")
    numbering.set(qn("w:start"), "1")
    margins = section._sectPr.find(qn("w:pgMar"))  # pylint: disable=protected-access
    assert margins is not None
    margins.addnext(numbering)


def _write_running_header(section: Section, parts: Iterable[str | PageNumber], template: TemplateSettings) -> None:
    holder = section.header if template.running_header.position == "top" else section.footer
    holder.is_linked_to_previous = False
    [paragraph] = holder.paragraphs
    paragraph.style = _RUNNING_HEADER
    paragraph.alignment = _ALIGNMENTS[template.running_header.alignment]
    for part in parts:
        if isinstance(part, PageNumber):
            _add_page_field(paragraph)
        else:
            paragraph.add_run(part)


def _add_page_field(paragraph: Paragraph) -> None:
    """Add a PAGE field; Word replaces the "1" it holds with the number of each page."""
    for kind in ("begin", "instruction", "separate", "result", "end"):
        run = paragraph.add_run("1" if kind == "result" else "", style=_PAGE_NUMBER)
        if kind == "instruction":
            instruction = OxmlElement("w:instrText")
            instruction.text = "PAGE"
            run._r.append(instruction)  # pylint: disable=protected-access
        elif kind != "result":
            mark = OxmlElement("w:fldChar")
            mark.set(qn("w:fldCharType"), kind)
            run._r.append(mark)  # pylint: disable=protected-access


# ---------------------------------------------------------------- title page


def _write_title_page(document: WordDocument, page: TitlePage, template: TemplateSettings) -> None:
    details = list(page.contact_lines)
    if page.word_count is not None:
        details[:1] = [f"{details[0] if details else ''}\t{page.word_count}"]
    for index, line in enumerate(details):
        paragraph = document.add_paragraph(line, style=_CONTACT)
        if index == 0 and page.word_count is not None:
            paragraph.paragraph_format.tab_stops.add_tab_stop(Mm(template.page.text_width_mm()), WD_TAB_ALIGNMENT.RIGHT)
    title = document.add_paragraph(page.title, style=_BOOK_TITLE)
    title.paragraph_format.space_before = Pt(_space_above_title(len(details), template))
    if page.byline is not None:
        document.add_paragraph(page.byline, style=_BYLINE)


def _space_above_title(lines_above: int, template: TemplateSettings) -> int:
    """The points that put the title near the middle of the page, or a little below the details when they reach that far."""
    page = template.page
    half_height = (page.size_mm()[1] - page.margin_top_mm - page.margin_bottom_mm) * _POINTS_PER_MM / 2
    line = template.body.size_pt * _LINE_HEIGHT
    return round(max(half_height - (lines_above + 2) * line, 2 * line))


def _start_chapters_section(document: WordDocument) -> Section:
    """End the title page's section in its last paragraph, because ending it in an empty one could spill onto a second page."""
    section: Section = document.add_section(WD_SECTION.NEW_PAGE)
    last, section_end = document.paragraphs[-2:]
    properties = section_end._p.get_or_add_pPr().find(qn("w:sectPr"))  # pylint: disable=protected-access
    assert properties is not None
    last._p.get_or_add_pPr().append(properties)  # pylint: disable=protected-access
    section_end._p.getparent().remove(section_end._p)  # pylint: disable=protected-access
    return section


# ---------------------------------------------------------------- blocks


def _write_blocks(document: WordDocument, plan: ExportPlan) -> None:
    for index, block in enumerate(plan.blocks):
        if isinstance(block, Heading):
            heading = document.add_paragraph("\n".join(block.lines), style=_HEADING)
            if index == 0 and plan.title_page is not None:
                # Readers that ignore the section break, such as docx-preview, would run the chapter on below the title.
                heading.paragraph_format.page_break_before = True
        elif isinstance(block, SceneBreak):
            document.add_paragraph(block.marker, style=_SCENE_BREAK)
        else:
            _write_paragraph(document, block, plan.template)


def _write_paragraph(document: WordDocument, block: StyledParagraph, template: TemplateSettings) -> None:
    enlarged, rest = _split_runs(block.runs, block.drop_cap_length)
    if enlarged:
        _write_drop_cap(document, enlarged, template)
    paragraph = document.add_paragraph(style=_PARAGRAPH_STYLES[block.style])
    if enlarged:
        paragraph.paragraph_format.first_line_indent = Mm(0)
    for run in rest:
        _add_run(paragraph, run)


def _split_runs(runs: Sequence[TextRun], length: int) -> tuple[list[TextRun], list[TextRun]]:
    """*runs* cut after *length* characters."""
    before: list[TextRun] = []
    after: list[TextRun] = []
    for run in runs:
        head, tail = run.text[:length], run.text[length:]
        length -= len(head)
        if head:
            before.append(replace(run, text=head))
        if tail:
            after.append(replace(run, text=tail))
    return before, after


def _add_run(paragraph: Paragraph, text: TextRun) -> Run:
    run = paragraph.add_run(text.text)
    run.bold, run.italic, run.underline = text.bold, text.italic, text.underline
    if text.font is not None:
        _set_font(run, text.font)
    if text.size_pt is not None:
        run.font.size = Pt(min(text.size_pt, _LARGEST_WORD_FONT_PT))
    return run


def _write_drop_cap(document: WordDocument, letters: Sequence[TextRun], template: TemplateSettings) -> None:
    """Write *letters* as a framed paragraph of their own, which the next paragraph's lines run around."""
    settings, style, spacing = template.drop_cap, template.first_paragraph, template.line_spacing
    line = spacing.value if spacing.kind == "exact" else spacing.value * style.size_pt * _LINE_HEIGHT
    height = settings.height_lines * line
    # The letter reaches from the top of the first line's capitals down to the last line's baseline.
    size = ((settings.height_lines - 1) * line + _CAPITAL_HEIGHT * style.size_pt) / _CAPITAL_HEIGHT
    lowered = (1 - _BASELINE_IN_EXACT_LINE) * height - _DEPTH_BELOW_BASELINE * style.size_pt

    paragraph = document.add_paragraph(style=_DROP_CAP)
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.line_spacing = Pt(height)
    paragraph.paragraph_format.space_after = Pt(0)
    _add_frame(paragraph, settings.position == "margin", settings.height_lines, settings.gap_mm)
    for letter in letters:
        run = _add_run(paragraph, replace(letter, font=settings.font or letter.font, size_pt=round(size * 2) / 2))
        _lower(run, lowered)


def _add_frame(paragraph: Paragraph, in_margin: bool, lines: int, gap_mm: float) -> None:
    frame = OxmlElement("w:framePr")
    for name, value in (
        ("w:dropCap", "margin" if in_margin else "drop"),
        ("w:lines", str(lines)),
        ("w:hSpace", str(round(gap_mm * _TWIPS_PER_MM))),
        ("w:wrap", "around"),
        ("w:vAnchor", "text"),
        ("w:hAnchor", "page" if in_margin else "text"),
    ):
        frame.set(qn(name), value)
    properties = paragraph._p.get_or_add_pPr()  # pylint: disable=protected-access
    # The schema fixes the order of these elements: a frame comes after pStyle and keepNext.
    keep_with_next = properties.find(qn("w:keepNext"))
    assert keep_with_next is not None
    keep_with_next.addnext(frame)


def _lower(run: Run, points: float) -> None:
    position = OxmlElement("w:position")
    position.set(qn("w:val"), str(-round(points * 2)))
    properties = run._r.get_or_add_rPr()  # pylint: disable=protected-access
    size = properties.find(qn("w:sz"))
    assert size is not None
    size.addprevious(position)
