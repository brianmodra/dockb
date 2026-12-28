"""The parts that the MCP tools answer a chapter's markdown in."""

import json
from typing import Any

import pytest

from dockb.infrastructure.markdown.writer import SpeakerMark, render_chapter_markdown
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import SceneBreak
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.services.mcp_chapter_text import ChapterMarkup, chapter_answer, text_match_items
from dockb.services.response_limit import MAX_RESPONSE_CHARS


def _paragraph(paragraph_id: str, *sentences: str) -> Paragraph:
    paragraph = Paragraph(id=paragraph_id)
    for number, text in enumerate(sentences):
        sentence = Sentence()
        sentence.tokens.append(Token(id=f"{paragraph_id}-t{number}", text=text))
        paragraph.sentences.append(sentence)
    return paragraph


def _chapter(*paragraphs: Paragraph, **fields: Any) -> Chapter:
    chapter = Chapter(id="c7", title="Opening 7", **fields)
    for paragraph in paragraphs:
        chapter.paragraphs.append(paragraph)
    return chapter


_MARKUP = ChapterMarkup(
    pov_title="Karakas",
    mentions={"p1": "Cooper"},
    names={"p1-t0": "Cooper"},
    speakers={"p0-t0": SpeakerMark("Karakas", "u1")},
)
_ATTRS: dict[str, object] = {"id": "c7", "title": "Opening 7", "act": "Act 1", "category": "Chapter", "pov": "Karakas"}


def _whole_file(chapter: Chapter) -> str:
    return render_chapter_markdown(chapter, None, _ATTRS, mentions=_MARKUP.mentions, names=_MARKUP.names, speakers=_MARKUP.speakers)


def _parts(chapter: Chapter) -> list[dict[str, Any]]:
    parts = []
    offset: int | None = 0
    while offset is not None:
        answer = chapter_answer(chapter, 6, _MARKUP, offset)
        assert len(json.dumps(answer, ensure_ascii=False)) <= MAX_RESPONSE_CHARS
        assert answer["total"] == len(chapter.paragraphs)
        parts.append(answer["items"][0])
        assert answer["next_offset"] is None or answer["next_offset"] > offset
        offset = answer["next_offset"]
    return parts


def test_a_short_chapter_is_answered_as_its_canonical_file() -> None:
    chapter = _chapter(_paragraph("p0", "“Where?”"), _paragraph("p1", "Cooper", "Left."), act="Act 1")

    answer = chapter_answer(chapter, 6, _MARKUP, 0)

    assert answer == {
        "items": [{"chapter": {"id": "c7", "title": "Opening 7", "index": 6}, "markdown": _whole_file(chapter)}],
        "total": 2,
        "next_offset": None,
    }
    for written in ("pov: Karakas", 'data-mentions="Cooper"', 'character="Cooper"', 'speaker="Karakas"'):
        assert written in answer["items"][0]["markdown"]


def test_the_parts_of_a_long_chapter_joined_by_a_newline_are_the_whole_file() -> None:
    paragraphs = [_paragraph(f"p{number}", 'A "quoted" line. ' * 60, "") for number in range(100)]
    chapter = _chapter(*paragraphs, act="Act 1")
    chapter.scene_breaks = [SceneBreak(id=f"s{number}", before_paragraph_id=f"p{number}") for number in range(1, 100, 3)]

    parts = _parts(chapter)

    assert len(parts) > 1
    assert "\n".join(part["markdown"] for part in parts) == _whole_file(chapter)
    assert all("pov: Karakas" not in part["markdown"] for part in parts[1:])
    assert all("sentences_omitted" not in part for part in parts)


@pytest.mark.parametrize("long_position", [0, 1])
def test_a_paragraph_too_long_for_an_answer_keeps_its_leading_sentences(long_position: int) -> None:
    paragraphs = [_paragraph("p0", "Short."), _paragraph("p1", "Short."), _paragraph("p2", "Short.")]
    paragraphs[long_position] = _paragraph("long", *[f"{number} " + "x" * 1000 for number in range(100)])

    parts = _parts(_chapter(*paragraphs))

    [shortened] = [part for part in parts if "sentences_omitted" in part]
    kept = 100 - shortened["sentences_omitted"]
    assert 0 < kept < 100
    assert f"\n{kept - 1} x" in shortened["markdown"]
    assert f"\n{kept} x" not in shortened["markdown"]
    assert shortened["markdown"].endswith("</span>\n")
    read = "".join(part["markdown"] for part in parts)
    assert all(f'data-par-id="{paragraph.id}"' in read for paragraph in paragraphs)


def test_a_sentence_too_long_for_an_answer_is_left_out_and_reading_goes_on() -> None:
    parts = _parts(_chapter(_paragraph("p0", "x" * 2 * MAX_RESPONSE_CHARS), _paragraph("p1", "After.")))

    assert parts[0]["sentences_omitted"] == 1
    assert "After." in parts[1]["markdown"]


def test_an_offset_past_the_last_paragraph_answers_no_items() -> None:
    chapter = _chapter(_paragraph("p0", "One."))

    assert chapter_answer(chapter, 6, _MARKUP, 1) == {"items": [], "total": 1, "next_offset": None}
    assert chapter_answer(chapter, 6, _MARKUP, 9) == {"items": [], "total": 1, "next_offset": None}


def test_a_chapter_without_paragraphs_answers_its_front_matter() -> None:
    answer = chapter_answer(_chapter(act="Act 1"), 6, _MARKUP, 0)

    assert answer["items"][0]["markdown"] == _whole_file(_chapter(act="Act 1"))
    assert (answer["total"], answer["next_offset"]) == (0, None)


def test_a_chapter_without_a_point_of_view_has_no_pov_line() -> None:
    answer = chapter_answer(_chapter(_paragraph("p0", "One.")), 6, ChapterMarkup(), 0)

    assert "pov" not in answer["items"][0]["markdown"]


def test_text_matches_are_grouped_by_chapter_in_reading_order() -> None:
    def row(chapter: int, paragraph: int) -> dict[str, Any]:
        names = {"chapter_id": f"c{chapter}", "chapter_title": f"Opening {chapter}", "chapter_index": chapter}
        return {**names, "id": f"p{chapter}{paragraph}", "index": paragraph}

    assert text_match_items([row(0, 2), row(0, 5), row(3, 1)]) == [
        {
            "chapter": {"id": "c0", "title": "Opening 0", "index": 0},
            "paragraphs": [{"id": "p02", "index": 2}, {"id": "p05", "index": 5}],
        },
        {"chapter": {"id": "c3", "title": "Opening 3", "index": 3}, "paragraphs": [{"id": "p31", "index": 1}]},
    ]
