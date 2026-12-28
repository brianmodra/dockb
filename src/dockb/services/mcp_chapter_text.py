"""The answers of the MCP tools ``get_chapter`` and ``find_text`` (``infrastructure/mcp/README_tools.md``)."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from typing import Any

from dockb.infrastructure.markdown.writer import SpeakerMark, render_chapter_markdown, serialize_paragraph_at
from dockb.models.chapter import Chapter
from dockb.services.mcp_answers import chapter_reference, paragraph_reference
from dockb.services.response_limit import MAX_RESPONSE_CHARS, json_chars

_BLOCK_SEPARATOR = "\n\n"


@dataclass(frozen=True)
class ChapterMarkup:
    """What the canonical file says about a chapter besides its text, as ``render_chapter_markdown`` takes it."""

    pov_title: str = ""
    mentions: Mapping[str, str] = field(default_factory=dict)
    names: Mapping[str, str] = field(default_factory=dict)
    speakers: Mapping[str, SpeakerMark] = field(default_factory=dict)


def chapter_answer(chapter: Chapter, index: int, markup: ChapterMarkup, offset: int) -> dict[str, Any]:
    """The part of *chapter*'s canonical file that starts at paragraph *offset* and fits in one answer.

    The front matter comes with the first part only. The parts joined by a
    newline are the whole file.
    """
    total = len(chapter.paragraphs)
    if offset and offset >= total:
        return {"items": [], "total": total, "next_offset": None}
    item: dict[str, Any] = {"chapter": chapter_reference(str(chapter.id), chapter.title, index), "markdown": ""}
    front_matter = _front_matter(chapter, markup) if offset == 0 else ""
    room = MAX_RESPONSE_CHARS - json_chars({"items": [{**item, "sentences_omitted": total}], "total": total, "next_offset": total})
    room -= _chars_in_json(front_matter)

    blocks: list[str] = []
    position = offset
    while position < total:
        block = _paragraph(chapter, position, markup)
        needed = _chars_in_json(_BLOCK_SEPARATOR + block)
        if needed > room:
            if position == offset:
                block, item["sentences_omitted"] = _shortened_paragraph(chapter, position, markup, room)
                blocks.append(block)
                position += 1
            break
        blocks.append(block)
        room -= needed
        position += 1
    item["markdown"] = _joined(front_matter, blocks)
    return {"items": [item], "total": total, "next_offset": position if position < total else None}


def text_match_items(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One item for each chapter of *rows*, which ``ChapterRepository.find_paragraphs_matching`` answers in reading order."""
    return [
        {
            "chapter": chapter_reference(chapter_id, title, index),
            "paragraphs": [paragraph_reference(row["id"], row["index"]) for row in matches],
        }
        for (chapter_id, title, index), matches in groupby(
            rows, key=lambda row: (row["chapter_id"], row["chapter_title"], row["chapter_index"])
        )
    ]


def _front_matter(chapter: Chapter, markup: ChapterMarkup) -> str:
    attrs: dict[str, object] = {"id": chapter.id, "title": chapter.title}
    if chapter.act:
        attrs["act"] = chapter.act
    attrs["category"] = chapter.category
    if markup.pov_title:
        attrs["pov"] = markup.pov_title
    return render_chapter_markdown(chapter.model_copy(update={"paragraphs": []}), None, attrs)


def _paragraph(chapter: Chapter, position: int, markup: ChapterMarkup, sentence_count: int | None = None) -> str:
    return serialize_paragraph_at(
        chapter, position, mentions=markup.mentions, names=markup.names, speakers=markup.speakers, sentence_count=sentence_count
    )


def _shortened_paragraph(chapter: Chapter, position: int, markup: ChapterMarkup, room: int) -> tuple[str, int]:
    """The paragraph with the leading sentences that fit in *room*, and how many are left out."""
    sentence_total = len(chapter.paragraphs[position].sentences)
    fitting = bisect_right(
        range(sentence_total + 1),
        room,
        key=lambda count: _chars_in_json(_BLOCK_SEPARATOR + _paragraph(chapter, position, markup, count)),
    )
    kept = max(fitting - 1, 0)
    return _paragraph(chapter, position, markup, kept), sentence_total - kept


def _joined(front_matter: str, blocks: Sequence[str]) -> str:
    body = _BLOCK_SEPARATOR.join(block for block in blocks if block)
    return "\n".join(part for part in (front_matter, body and f"{body}\n") if part)


def _chars_in_json(text: str) -> int:
    return json_chars(text) - len('""')
