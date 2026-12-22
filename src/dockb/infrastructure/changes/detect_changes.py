"""Detect paragraph-level changes between a hydrated chapter and a markdown file."""

from __future__ import annotations

import html
import re
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any, get_args

from dockb.infrastructure.markdown import front_matter, layout, scene_breaks, spans
from dockb.infrastructure.markdown.manual_speakers import SPEAKERS_ATTR, parse_speakers_attr
from dockb.models.chapter import Chapter, Gender
from dockb.models.formatting import FormatRun, LayoutKind, LayoutVariant
from dockb.models.paragraph import Paragraph

TidyText = Callable[[str, list[FormatRun]], tuple[str, list[FormatRun]]]


@dataclass
class ChangedParagraph:
    """A paragraph present on both sides whose text or layout differs."""

    par_id: str
    text: str
    layout_kind: LayoutKind = "normal"
    layout_variant: LayoutVariant = ""
    format_runs: list[FormatRun] = field(default_factory=list)
    manual_speakers: list[str] = field(default_factory=list)


@dataclass
class NewParagraph:
    """A paragraph present only in the new markdown (no id, or id unknown to the DB)."""

    text: str
    after_id: str | None = None
    at_start: bool = False
    layout_kind: LayoutKind = "normal"
    layout_variant: LayoutVariant = ""
    format_runs: list[FormatRun] = field(default_factory=list)
    manual_speakers: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SceneBreakPlacement:
    """A scene break in the new markdown, placed before an old paragraph (*before_id*) or a new one (*before_new*).

    *before_new* indexes ``ChapterDiff.new``, because a new paragraph has no id until it is built.
    """

    scene_id: str
    before_id: str | None = None
    before_new: int | None = None


@dataclass
class ChapterDiff:  # pylint: disable=too-many-instance-attributes
    """The result of diffing a chapter: what to rehydrate, add, and delete.

    ``chapter_id`` is the resolved chapter identity — the front-matter id of the
    diffed file when present, otherwise the id assigned by ``create_chapter``.
    ``title`` is the front-matter title, else ``title_fallback``. ``front_id`` is
    the file's front-matter id, if any; ``created`` is True when ``create_chapter``
    supplied the old side.
    """

    changed: list[ChangedParagraph] = field(default_factory=list)
    new: list[NewParagraph] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    chapter_id: str = ""
    title: str = ""
    act: str = ""
    category: str = ""
    front_id: str | None = None
    created: bool = False
    first_name: str = ""
    surname: str = ""
    middle_names: list[str] = field(default_factory=list)
    nicknames: list[str] = field(default_factory=list)
    age: int | None = None
    location: str = ""
    gender: Gender | None = None
    # The front matter's `pov` — a character chapter's title. None when the key
    # is absent (which a later save reads as "no POV"); "" when present but empty.
    pov: str | None = None
    scene_breaks: list[SceneBreakPlacement] = field(default_factory=list)
    scene_breaks_changed: bool = False

    def __bool__(self) -> bool:
        return bool(self.changed or self.new or self.deleted or self.scene_breaks_changed)


def detect_changes(  # pylint: disable=too-many-locals,too-many-arguments
    new_markdown: str,
    get_chapter: Callable[[str], Chapter | None],
    create_chapter: Callable[[str | None, str], Chapter],
    title_fallback: str = "",
    single_newline_paragraphs: bool = False,
    *,
    tidy_text: TidyText | None = None,
) -> ChapterDiff:
    """Classify paragraph changes between a chapter and a new markdown file.

    Only the *new* markdown is parsed. The old side is a hydrated chapter
    resolved through ``get_chapter`` (its paragraphs' ``get_text``) and never
    re-parsed. A file with no YAML front matter (or with an id no
    chapter answers for) has no old side: ``create_chapter`` supplies the empty
    skeleton and receives the resolved chapter title now. The resolved title is
    the front-matter ``title`` when present, else ``title_fallback``; it is also
    carried back on ``ChapterDiff.title``.

    With ``single_newline_paragraphs`` every body line is a paragraph block
    instead of a blank-line-separated one, so files whose paragraphs end in a
    single newline and whose sentences run on inside a line import correctly.

    *tidy_text* rewrites each paragraph's text and formatting runs before they
    are compared, so the diff carries the tidied paragraph.
    """
    front_id, front_title, front_act, front_category, attrs, body = _extract_front_matter(new_markdown)
    title = front_title or title_fallback
    character_props = _character_props(attrs)

    old_chapter = get_chapter(front_id) if front_id is not None else None
    created = False
    if old_chapter is None:
        old_chapter = create_chapter(front_id, title)
        created = True

    old_texts = {paragraph.id: _old_texts(paragraph) for paragraph in old_chapter.paragraphs}
    old_layouts = {paragraph.id: (paragraph.layout_kind, paragraph.layout_variant) for paragraph in old_chapter.paragraphs}
    old_runs = {paragraph.id: _old_format_runs(paragraph) for paragraph in old_chapter.paragraphs}
    old_speakers = {paragraph.id: list(paragraph.manual_speakers) for paragraph in old_chapter.paragraphs}
    found = _classify_blocks(
        _paragraph_blocks(body, single_newline_paragraphs),
        old_texts,
        _OldParagraphs(old_layouts, old_runs, old_speakers),
        bool(old_chapter.paragraphs),
        tidy_text,
    )
    old_breaks = {(scene.id, scene.before_paragraph_id) for scene in old_chapter.scene_breaks}
    new_breaks = {(placed.scene_id, placed.before_id) for placed in found.scene_breaks}

    return ChapterDiff(
        changed=found.changed,
        new=found.new,
        deleted=[paragraph.id for paragraph in old_chapter.paragraphs if paragraph.id not in found.seen_ids],
        scene_breaks=found.scene_breaks,
        scene_breaks_changed=new_breaks != old_breaks,
        chapter_id=old_chapter.id,
        title=title,
        act=front_act or "",
        category=front_category or "",
        front_id=front_id,
        created=created,
        **character_props,
    )


@dataclass
class _OldParagraphs:
    """What a block is compared against besides its text: each old paragraph's layout, formatting and corrections."""

    layouts: dict[str, tuple[LayoutKind, LayoutVariant]]
    runs: dict[str, list[FormatRun]]
    speakers: dict[str, list[str]]


@dataclass
class _ClassifiedBlocks:
    """What the new markdown's blocks hold, compared with the old chapter."""

    changed: list[ChangedParagraph] = field(default_factory=list)
    new: list[NewParagraph] = field(default_factory=list)
    seen_ids: set[str] = field(default_factory=set)
    scene_breaks: list[SceneBreakPlacement] = field(default_factory=list)


@dataclass
class _Paragraph:
    """One paragraph's worth of a block, as read."""

    par_id: str | None
    layout_kind: LayoutKind
    layout_variant: LayoutVariant
    text: str
    format_runs: list[FormatRun]
    manual_speakers: list[str]


def _paragraphs_and_breaks(block: str) -> Iterator[_Paragraph | scene_breaks.Marker]:
    """The paragraphs and scene breaks of one block, in order.

    A scene-break line inside a paragraph splits it. The first part with text keeps the paragraph's id and its speaker
    corrections, which count the paragraph's quotes; every part keeps the layout.
    """
    par_id, layout_kind, layout_variant, text, format_runs, manual_speakers = _parse_block(block)
    for piece in scene_breaks.split_at_markers(text, format_runs):
        if isinstance(piece, scene_breaks.Marker):
            yield piece
            continue
        yield _Paragraph(par_id, layout_kind, layout_variant, piece.text, piece.runs, manual_speakers)
        if piece.text.strip():
            par_id, manual_speakers = None, []


def _classify_blocks(  # pylint: disable=too-many-locals
    blocks: list[str],
    old_texts: dict[str, str],
    old: _OldParagraphs,
    chapter_has_paragraphs: bool,
    tidy_text: TidyText | None,
) -> _ClassifiedBlocks:
    """Classify every paragraph block and scene break.

    *anchor* is the nearest preceding block that survives (an unchanged or
    changed paragraph); consecutive new blocks all carry the same anchor, and a
    leading-new block is flagged ``at_start`` only when the old chapter already
    has paragraphs (so placement at the start matters). A paragraph whose text
    is unchanged but whose span's layout differs from the old side's counts as
    changed too — the layout lives beside the text.

    A scene break stands between two paragraphs, so one before the first paragraph or after the last is dropped, and
    breaks with no paragraph between them are one break, the first.
    """
    found = _ClassifiedBlocks()
    anchor: str | None = None
    pending_break: scene_breaks.Marker | None = None
    paragraph_seen = False
    for block in blocks:
        if not block:
            continue
        for item in _paragraphs_and_breaks(block):
            if isinstance(item, scene_breaks.Marker):
                if pending_break is None and paragraph_seen:
                    pending_break = item
                continue
            text, format_runs = item.text, item.format_runs
            if tidy_text is not None:
                text, format_runs = tidy_text(text, format_runs)
            par_id = item.par_id
            if not text.strip():
                if par_id is not None:
                    found.seen_ids.add(par_id)
                continue
            if par_id is None or par_id not in old_texts:
                placement = _BreakTarget(before_new=len(found.new))
                found.new.append(
                    NewParagraph(
                        text,
                        after_id=anchor,
                        at_start=anchor is None and chapter_has_paragraphs,
                        layout_kind=item.layout_kind,
                        layout_variant=item.layout_variant,
                        format_runs=format_runs,
                        manual_speakers=item.manual_speakers,
                    )
                )
            else:
                placement = _BreakTarget(before_id=par_id)
                if (
                    _without_line_ends(text, format_runs) != _without_line_ends(old_texts[par_id], old.runs.get(par_id, []))
                    or (item.layout_kind, item.layout_variant) != old.layouts.get(par_id, ("normal", ""))
                    or item.manual_speakers != old.speakers.get(par_id, [])
                ):
                    found.changed.append(
                        ChangedParagraph(par_id, text, item.layout_kind, item.layout_variant, format_runs, item.manual_speakers)
                    )
                anchor = par_id
            if par_id is not None:
                found.seen_ids.add(par_id)
            paragraph_seen = True
            if pending_break is not None:
                scene_id = pending_break.scene_id or str(uuid.uuid4())
                found.scene_breaks.append(SceneBreakPlacement(scene_id, placement.before_id, placement.before_new))
                pending_break = None

    return found


@dataclass(frozen=True)
class _BreakTarget:
    before_id: str | None = None
    before_new: int | None = None


def _without_line_ends(text: str, runs: list[FormatRun]) -> tuple[str, list[FormatRun]]:
    """*text* without the whitespace that ends each line, and *runs* moved to cover the same characters.

    The graph's side of the comparison never has that whitespace.
    """
    lines = text.split("\n")
    trimmed_offsets: list[int] = []
    line_start = 0
    for line in lines:
        kept = len(line.rstrip())
        trimmed_offsets.extend(line_start + min(column, kept) for column in range(len(line) + 1))
        line_start += kept + 1
    moved = [replace(run, start=trimmed_offsets[run.start], end=trimmed_offsets[run.end]) for run in runs]
    return "\n".join(line.rstrip() for line in lines), spans.merge_runs(moved)


def _old_format_runs(paragraph: Paragraph) -> list[FormatRun]:
    """Formatting runs over one hydrated paragraph's canonical text."""
    if paragraph.dirty or not paragraph.sentences:
        return []
    runs: list[FormatRun] = []
    offset = 0
    for sentence in paragraph.sentences:
        text = sentence.get_text().rstrip()
        if not text.strip():
            continue
        position = 0
        for token in sentence.tokens:
            start = position
            end = position + len(token.text) + len(token.trailing_ws)
            position = end
            style, weight, family, size = token.format_key()
            if any((style.value, weight.value, family.value, size)):
                clipped_start = max(start, 0)
                clipped_end = min(end, len(text))
                if clipped_start < clipped_end:
                    runs.append(
                        FormatRun(
                            offset + clipped_start,
                            offset + clipped_end,
                            style,
                            weight,
                            family,
                            size,
                        )
                    )
        offset += len(text) + 1
    return spans.merge_runs(runs)


def _old_texts(paragraph: Paragraph) -> str:
    """Paragraph text for one hydrated paragraph, in the canonical sentence-per-line form.

    The canonical file holds one sentence per line; join the old sentences the
    same way (matching ``writer._serialize_paragraph``), so a re-imported file
    does not read as a change just because sentences stop at newlines.
    """
    if paragraph.dirty or not paragraph.sentences:
        return paragraph.text
    lines = [sentence.get_text().rstrip() for sentence in paragraph.sentences if sentence.get_text().strip()]
    return "\n".join(lines)


def _paragraph_blocks(body: str, single_newline: bool) -> list[str]:
    """Split *body* into paragraph blocks.

    Blocks are blank-line (``\\n\\n``) separated by default. In single-newline
    mode every line is its own block — the lines that belong to a span-wrapped
    paragraph (written with structural newlines around them) stay together, so a
    canonical file re-imported under the mode is not shredded into fake blocks.
    """
    if not single_newline:
        return [part.strip() for part in body.split("\n\n")]
    blocks: list[str] = []
    span_lines: list[str] = []
    for line in body.split("\n"):
        if span_lines or ("<span" in line and "</span>" not in line):
            span_lines.append(line)
            if "</span>" in line:
                blocks.append("\n".join(span_lines).strip())
                span_lines = []
            continue
        blocks.append(line.strip())
    if span_lines:
        blocks.append("\n".join(span_lines).strip())
    return blocks


def _parse_block(  # pylint: disable=too-many-locals
    block: str,
) -> tuple[str | None, LayoutKind, LayoutVariant, str, list[FormatRun], list[str]]:
    """Parse one paragraph block into ``(par_id, layout_kind, layout_variant, text)``.

    One identity span usually wraps the whole paragraph; its inner text minus the
    structural newlines after the open tag and before the close tag is the
    paragraph text, and its layout attributes — when present — are the
    paragraph's layout. A legacy ``data-quote-type`` is accepted. Loose text
    before, between, and after spans is kept at its position, so hand-typed
    content appended after the closing span still belongs to the same paragraph.
    A block whose spans carry no identity is a new paragraph, and keeps their formatting.
    """
    matches = spans.find_spans(block)
    if not matches:
        return None, "normal", "", block, [], []
    if not any(_span_attr(match.attrs, "data-par-id") for match in matches):
        text, format_runs = spans.formatting_from_markup(block)
        return None, "normal", "", text, format_runs, []

    parts: list[str] = []
    runs: list[FormatRun] = []
    length = 0
    par_id: str | None = None
    layout_kind: LayoutKind = "normal"
    layout_variant: LayoutVariant = ""
    manual_speakers: list[str] = []
    position = 0
    for match in matches:
        loose = html.unescape(block[position : match.start])
        parts.append(loose)
        length += len(loose)
        tag = match.attrs
        span_par_id = _span_attr(tag, "data-par-id")
        if par_id is None and span_par_id:
            par_id = span_par_id
            layout_kind, layout_variant = layout.parse_layout(
                _span_attr(tag, layout.LAYOUT_KIND_ATTR),
                _span_attr(tag, layout.LAYOUT_VARIANT_ATTR),
                _span_attr(tag, layout.LEGACY_QUOTE_ATTR),
            )
            manual_speakers = parse_speakers_attr(_span_attr(tag, SPEAKERS_ATTR))
        inner_text, inner_runs = spans.formatting_from_markup(match.inner.strip("\n"))
        parts.append(inner_text)
        runs.extend(spans.shift_runs(inner_runs, length))
        length += len(inner_text)
        position = match.end
    tail = html.unescape(block[position:])
    parts.append(tail)

    return par_id, layout_kind, layout_variant, "".join(parts), spans.merge_runs(runs), manual_speakers


def _span_attr(tag: str, name: str) -> str | None:
    match = re.search(rf'\b{name}="([^"]*)"', tag)
    if not match:
        return None
    return html.unescape(match.group(1))


def _extract_front_matter(
    content: str,
) -> tuple[str | None, str | None, str | None, str | None, dict[str, Any], str]:
    """Read an optional YAML front matter block; return its ``id``, ``title``, ``act``, ``category``, all attrs, and the body.

    Front matter is optional: a file without it is a new chapter (no ``id``).
    A file that opens with ``---`` but is missing the closing ``---`` is malformed.
    """
    attrs, body = front_matter.parse(content)
    front_id = attrs.get("id")
    front_title = attrs.get("title")
    front_act = attrs.get("act")
    front_category = attrs.get("category")
    return (
        str(front_id) if front_id is not None else None,
        str(front_title) if front_title is not None else None,
        str(front_act) if front_act is not None else None,
        str(front_category) if front_category is not None else None,
        attrs,
        body,
    )


def _character_props(attrs: dict[str, Any]) -> dict[str, Any]:
    """Extract a character chapter's identity properties from the front matter *attrs*.

    A missing key stays the field's default, so a file that drops a property
    reads as the property being cleared — the front matter is the source.
    """
    if "pov" in attrs:
        front_pov = attrs.get("pov")
        pov_field = "" if front_pov is None else str(front_pov)
    else:
        pov_field = None
    front_gender = attrs.get("gender")
    if front_gender in (None, ""):
        gender = None
    elif front_gender not in get_args(Gender):
        raise ValueError(f"gender must be one of {', '.join(get_args(Gender))}")
    else:
        gender = front_gender
    return {
        "first_name": str(attrs.get("first_name") or ""),
        "surname": str(attrs.get("surname") or ""),
        "middle_names": [str(name) for name in (attrs.get("middle_names") or [])],
        "nicknames": [str(name) for name in (attrs.get("nicknames") or [])],
        "age": int(attrs["age"]) if attrs.get("age") is not None else None,
        "location": str(attrs.get("location") or ""),
        "gender": gender,
        "pov": pov_field,
    }
