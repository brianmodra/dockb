"""The settings an export template holds."""

from __future__ import annotations

import re
import unicodedata
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

Alignment = Literal["left", "center", "right", "justify"]

_PAPER_SIZES_MM = {"a4": (210.0, 297.0), "us_letter": (215.9, 279.4)}
_SMALLEST_TEXT_AREA_MM = 40.0
_SMALLEST_LINE_MM = 20.0
_LINE_AND_CONTROL_CATEGORIES = frozenset({"Cc", "Cs", "Zl", "Zp"})

HEADER_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
_KNOWN_PLACEHOLDERS = frozenset({"name", "title", "TITLE", "page"})


def single_line(value: str) -> str:
    """Refuse line breaks and control characters, which would break a heading or a file name."""
    if any(unicodedata.category(char) in _LINE_AND_CONTROL_CATEGORIES for char in value):
        raise ValueError("must be a single line without control characters")
    return value


def _named(value: str) -> str:
    if not value.strip():
        raise ValueError("a font needs a name")
    return value.strip()


SingleLine = Annotated[str, AfterValidator(single_line)]
FontName = Annotated[SingleLine, Field(max_length=100), AfterValidator(_named)]
LengthMm = Annotated[float, Field(ge=0, le=500)]
SpacePt = Annotated[float, Field(ge=0, le=500)]


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LineSpacing(_Settings):
    """Line spacing as a multiple of the font's own height, or as an exact number of points."""

    kind: Literal["multiple", "exact"] = "multiple"
    value: float = Field(default=2, ge=0.5, le=200)

    @model_validator(mode="after")
    def _multiple_is_readable(self) -> LineSpacing:
        if self.kind == "multiple" and self.value > 10:
            raise ValueError("line spacing can be at most 10 times the height of the text")
        return self


class TextStyle(_Settings):
    """The look of one kind of paragraph; the defaults are those of the standard body text."""

    font: FontName = "Times New Roman"
    size_pt: float = Field(default=12, ge=4, le=144)
    bold: bool = False
    italic: bool = False
    underline: bool = False
    alignment: Alignment = "left"
    first_line_indent_mm: float = Field(default=12.7, ge=-200, le=200)
    left_indent_mm: LengthMm = 0
    right_indent_mm: LengthMm = 0
    space_before_pt: SpacePt = 0
    space_after_pt: SpacePt = 0

    @model_validator(mode="after")
    def _first_line_starts_inside_the_margin(self) -> TextStyle:
        if self.left_indent_mm + self.first_line_indent_mm < 0:
            raise ValueError("the first line cannot start outside the left margin")
        return self


class PageSettings(_Settings):
    """Paper and margins."""

    paper: Literal["a4", "us_letter", "custom"] = "a4"
    custom_width_mm: float = Field(default=210, ge=50, le=550)
    custom_height_mm: float = Field(default=297, ge=50, le=550)
    margin_top_mm: LengthMm = 25.4
    margin_bottom_mm: LengthMm = 25.4
    margin_left_mm: LengthMm = 25.4
    margin_right_mm: LengthMm = 25.4
    chapter_on_new_page: bool = True

    def size_mm(self) -> tuple[float, float]:
        """The paper's width and height."""
        return _PAPER_SIZES_MM.get(self.paper, (self.custom_width_mm, self.custom_height_mm))

    def text_width_mm(self) -> float:
        """The width between the side margins."""
        return self.size_mm()[0] - self.margin_left_mm - self.margin_right_mm

    @model_validator(mode="after")
    def _margins_leave_room(self) -> PageSettings:
        text_height = self.size_mm()[1] - self.margin_top_mm - self.margin_bottom_mm
        if min(self.text_width_mm(), text_height) < _SMALLEST_TEXT_AREA_MM:
            raise ValueError("the margins leave no room for text")
        return self


class DropCapSettings(_Settings):
    """The large first letter of a chapter; *font* None is the paragraph's own."""

    position: Literal["none", "paragraph", "margin"] = "none"
    height_lines: int = Field(default=3, ge=2, le=10)
    font: FontName | None = None
    gap_mm: float = Field(default=0, ge=0, le=50)


class ChapterHeadingSettings(_Settings):
    """What a chapter heading says."""

    label: SingleLine = Field(default="Chapter", max_length=100)
    number: Literal["digits", "words", "none"] = "words"
    name_shown: bool = False
    name_position: Literal["same_line", "next_line"] = "same_line"
    capitals: Literal["as_written", "all"] = "as_written"

    @model_validator(mode="after")
    def _heading_says_something(self) -> ChapterHeadingSettings:
        if self.number == "none" and not self.name_shown:
            raise ValueError("a chapter heading must show the number or the name")
        return self


class TextOptions(_Settings):
    """How the writer's text is carried over."""

    dialogue_quotes: Literal["as_typed", "single", "double"] = "as_typed"
    scene_break_marker: SingleLine = Field(default="#", max_length=100)
    keep_monospace: bool = False
    keep_sizes: bool = False
    monospace_font: FontName = "Courier New"


class TitlePageSettings(_Settings):
    """Whether there is a title page, and what it shows besides the title and byline."""

    enabled: bool = True
    contact_details: bool = True
    word_count: Literal["none", "nearest_100", "nearest_1000", "exact"] = "nearest_1000"


class RunningHeaderSettings(_Settings):
    """The line repeated on every page but the title page."""

    enabled: bool = True
    position: Literal["top", "bottom"] = "top"
    alignment: Literal["left", "center", "right"] = "right"
    text: SingleLine = Field(default="{name} / {TITLE} / {page}", max_length=200)

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> RunningHeaderSettings:
        for name in HEADER_PLACEHOLDER.findall(self.text):
            if name not in _KNOWN_PLACEHOLDERS:
                raise ValueError(f"{{{name}}} is not a placeholder the running header knows")
        return self


_QUOTE_STYLE = TextStyle(first_line_indent_mm=0, left_indent_mm=12.7, right_indent_mm=12.7)
_STANDARD_STYLES = {
    "body": TextStyle(),
    "first_paragraph": TextStyle(),
    "reading_quote": _QUOTE_STYLE,
    "writing_quote": _QUOTE_STYLE,
    "chapter_heading_style": TextStyle(first_line_indent_mm=0, alignment="center", space_before_pt=72, space_after_pt=24),
    "scene_break_style": TextStyle(first_line_indent_mm=0, alignment="center"),
}


class TemplateSettings(_Settings):
    """Everything about the look of an exported file; a field left out takes its standard value."""

    line_spacing: LineSpacing = LineSpacing()
    page: PageSettings = PageSettings()
    body: TextStyle = _STANDARD_STYLES["body"]
    first_paragraph: TextStyle = _STANDARD_STYLES["first_paragraph"]
    reading_quote: TextStyle = _STANDARD_STYLES["reading_quote"]
    writing_quote: TextStyle = _STANDARD_STYLES["writing_quote"]
    chapter_heading_style: TextStyle = _STANDARD_STYLES["chapter_heading_style"]
    scene_break_style: TextStyle = _STANDARD_STYLES["scene_break_style"]
    drop_cap: DropCapSettings = DropCapSettings()
    chapter_heading: ChapterHeadingSettings = ChapterHeadingSettings()
    text: TextOptions = TextOptions()
    title_page: TitlePageSettings = TitlePageSettings()
    running_header: RunningHeaderSettings = RunningHeaderSettings()

    @model_validator(mode="before")
    @classmethod
    def _complete_partial_styles(cls, values: Any) -> Any:
        """Fill each style from its own standard style, because TextStyle's defaults are the body's."""
        if not isinstance(values, dict):
            return values
        completed = dict(values)
        for name, standard in _STANDARD_STYLES.items():
            if isinstance(completed.get(name), dict):
                completed[name] = {**standard.model_dump(), **completed[name]}
        return completed

    @model_validator(mode="after")
    def _indents_leave_room(self) -> TemplateSettings:
        for name in _STANDARD_STYLES:
            style: TextStyle = getattr(self, name)
            indents = style.left_indent_mm + style.right_indent_mm + max(style.first_line_indent_mm, 0)
            if self.page.text_width_mm() - indents < _SMALLEST_LINE_MM:
                raise ValueError(f"the indents of the {name.removesuffix('_style').replace('_', ' ')} style leave no room for text")
        return self


STANDARD_MANUSCRIPT = TemplateSettings()
