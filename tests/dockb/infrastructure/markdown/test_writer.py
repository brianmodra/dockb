"""Tests for the shared chapter-to-markdown serializer."""

from __future__ import annotations

import re

from dockb.infrastructure.markdown import writer
from dockb.models.chapter import Chapter
from dockb.models.formatting import Decoration, Family, FormatRun, Style, Weight
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import SceneBreak
from dockb.models.sentence import Sentence
from dockb.models.token import Token


def _make_sentence(text: str) -> Sentence:
    token = Token()
    token.set_text(text)
    sentence = Sentence()
    sentence.tokens.append(token)
    return sentence


def _make_paragraph(*texts: str, p_id: str = "p1") -> Paragraph:
    paragraph = Paragraph(id=p_id)
    for text in texts:
        paragraph.sentences.append(_make_sentence(text))
    return paragraph


def _chapter(*paragraphs: Paragraph, c_id: str = "c1", title: str = "T", act: str = "") -> Chapter:
    chapter = Chapter(id=c_id, title=title, act=act)
    for paragraph in paragraphs:
        chapter.paragraphs.append(paragraph)
    return chapter


class TestSerializeBody:  # pylint: disable=too-many-public-methods
    def test_single_paragraph(self, nlp):
        chapter = _chapter(_make_paragraph("First paragraph.", p_id="p1"))
        assert writer.serialize_body(chapter, nlp) == '<span data-par-id="p1">\nFirst paragraph.\n</span>'

    def test_paragraphs_separated_by_blank_line(self, nlp):
        chapter = _chapter(_make_paragraph("Para one.", p_id="p1"), _make_paragraph("Para two.", p_id="p2"))
        assert writer.serialize_body(chapter, nlp) == (
            '<span data-par-id="p1">\nPara one.\n</span>\n\n' '<span data-par-id="p2">\nPara two.\n</span>'
        )

    def test_sentence_per_line_inside_paragraph(self, nlp):
        chapter = _chapter(_make_paragraph("First sentence.", "Second sentence.", p_id="p1"))
        assert writer.serialize_body(chapter, nlp) == ('<span data-par-id="p1">\nFirst sentence.\nSecond sentence.\n</span>')

    def test_spans_carry_the_layout(self, nlp):
        chapter = _chapter(_make_paragraph("Quoted.", p_id="p1"))
        chapter.paragraphs[0].layout_kind = "quoted"
        chapter.paragraphs[0].layout_variant = "reading"
        assert writer.serialize_body(chapter, nlp) == (
            '<span data-par-id="p1" data-layout-kind="quoted" data-layout-variant="reading">\nQuoted.\n</span>'
        )

    def test_spans_carry_the_manual_speakers_as_written(self, nlp):
        chapter = _chapter(_make_paragraph("Quoted.", p_id="p1"))
        chapter.paragraphs[0].manual_speakers = ["1:Mary@3fa2", "garbled"]
        assert writer.serialize_body(chapter, nlp) == '<span data-par-id="p1" data-speakers="1:Mary@3fa2,garbled">\nQuoted.\n</span>'

    def test_normal_layout_writes_no_layout_attributes(self, nlp):
        chapter = _chapter(_make_paragraph("Plain.", p_id="p1"))
        assert writer.serialize_body(chapter, nlp) == '<span data-par-id="p1">\nPlain.\n</span>'

    def test_spans_carry_escaped_mentions(self, nlp):
        chapter = _chapter(
            _make_paragraph("First.", p_id="p1"),
            _make_paragraph("Second.", p_id="p2"),
            _make_paragraph("Third.", p_id="p3"),
        )
        chapter.paragraphs[1].layout_kind = "quoted"
        chapter.paragraphs[1].layout_variant = "reading"
        assert writer.serialize_body(
            chapter,
            nlp,
            mentions={"p1": "Veronica,Jael", "p2": 'Mary & "Joe"', "p3": ""},
        ) == (
            '<span data-par-id="p1" data-mentions="Veronica,Jael">\nFirst.\n</span>\n\n'
            '<span data-par-id="p2" data-mentions="Mary &amp; &quot;Joe&quot;" data-layout-kind="quoted"'
            ' data-layout-variant="reading">\nSecond.\n</span>\n\n'
            '<span data-par-id="p3">\nThird.\n</span>'
        )

    def test_render_writes_mentions_into_the_body(self, nlp):
        chapter = _chapter(_make_paragraph("First.", p_id="p1"))
        rendered = writer.render_chapter_markdown(chapter, nlp, mentions={"p1": "Veronica"})
        assert '<span data-par-id="p1" data-mentions="Veronica">\nFirst.\n</span>' in rendered

    def test_character_front_matter_is_written_back(self, nlp):
        chapter = _chapter(_make_paragraph("Name: Kiral Karakas.", p_id="p1"), c_id="ch1", title="Karakas")
        chapter.category = "Character"
        chapter.first_name = "Kiral"
        chapter.surname = "Karakas"
        chapter.middle_names = ["Edgar", "John"]
        chapter.nicknames = ["Adams", "Jer"]
        chapter.age = 34
        chapter.location = "York"
        chapter.gender = "male"

        rendered = writer.render_chapter_markdown(chapter, nlp)

        assert "first_name: Kiral" in rendered
        assert "surname: Karakas" in rendered
        assert "middle_names:" in rendered and "Edgar" in rendered
        assert "nicknames:" in rendered and "Adams" in rendered
        assert "age: 34" in rendered
        assert "location: York" in rendered
        assert "gender: male" in rendered

    def test_manuscript_chapters_write_no_character_front_matter(self, nlp):
        chapter = _chapter(_make_paragraph("Body.", p_id="p1"))

        rendered = writer.render_chapter_markdown(chapter, nlp)

        assert "first_name" not in rendered
        assert "nicknames" not in rendered
        assert "gender" not in rendered

    def test_spans_carry_paragraph_ids_and_no_sentence_id(self, nlp):
        chapter = _chapter(_make_paragraph("Alpha.", "Beta.", p_id="para-7"), _make_paragraph("Gamma.", p_id="para-8"))
        body = writer.serialize_body(chapter, nlp)
        assert body == ('<span data-par-id="para-7">\nAlpha.\nBeta.\n</span>\n\n' '<span data-par-id="para-8">\nGamma.\n</span>')
        assert "data-sen-id" not in body

    def test_wraps_formatted_runs_and_groups_equal_attributes(self, nlp):
        sentence = Sentence()
        sentence.tokens.append(Token(text="Hello", trailing_ws=" ", style=Style.ITALIC))
        sentence.tokens.append(Token(text="wide", trailing_ws=" ", style=Style.ITALIC, weight=Weight.BOLD))
        sentence.tokens.append(Token(text="world.", trailing_ws="", style=Style.ITALIC, weight=Weight.BOLD))
        paragraph = Paragraph(id="p1")
        paragraph.sentences.append(sentence)

        body = writer.serialize_body(_chapter(paragraph), nlp)

        assert body == (
            '<span data-par-id="p1">\n'
            '<span style="font-style: italic">Hello </span>'
            '<span style="font-style: italic; font-weight: bold">wide world.</span>\n'
            "</span>"
        )

    def test_formatted_runs_escape_text_and_leave_out_the_sentences_closing_whitespace(self, nlp):
        sentence = Sentence()
        sentence.tokens.append(Token(text="A <tag>", trailing_ws=" ", family=Family.MONOSPACE, size="2em"))
        paragraph = Paragraph(id="p1")
        paragraph.sentences.append(sentence)

        body = writer.serialize_body(_chapter(paragraph), nlp)

        assert body == ('<span data-par-id="p1">\n' '<span style="font-family: monospace; font-size: 2em">A &lt;tag&gt;</span>\n' "</span>")

    def test_writes_underline_as_a_text_decoration_alongside_italic(self, nlp):
        sentence = Sentence()
        sentence.tokens.append(Token(text="Hello.", trailing_ws="", style=Style.ITALIC, decoration=Decoration.UNDERLINE))
        paragraph = Paragraph(id="p1")
        paragraph.sentences.append(sentence)

        body = writer.serialize_body(_chapter(paragraph), nlp)

        assert body == (
            '<span data-par-id="p1">\n' '<span style="font-style: italic; text-decoration: underline">Hello.</span>\n' "</span>"
        )

    def test_unformatted_output_stays_byte_identical(self, nlp):
        paragraph = _make_paragraph("Plain text.", p_id="p1")
        assert writer.serialize_body(_chapter(paragraph), nlp) == '<span data-par-id="p1">\nPlain text.\n</span>'

    def test_falls_back_to_transient_runs_when_tokens_are_absent(self, nlp):
        sentence = Sentence(text="Hello wide world.")
        sentence.format_runs = [FormatRun(6, 11, style=Style.ITALIC)]
        paragraph = Paragraph(id="p1")
        paragraph.sentences.append(sentence)

        body = writer.serialize_body(_chapter(paragraph), nlp)

        assert body == ('<span data-par-id="p1">\n' 'Hello <span style="font-style: italic">wide </span>world.\n' "</span>")

    def test_html_escapes_sentence_text(self, nlp):
        chapter = _chapter(_make_paragraph('A <span> tag & "quotes".', p_id="p1"))
        assert writer.serialize_body(chapter, nlp) == ('<span data-par-id="p1">\nA &lt;span&gt; tag &amp; &quot;quotes&quot;.\n</span>')

    def test_hard_break_preserved(self, nlp):
        chapter = _chapter(_make_paragraph("Line one\\\nline two. Next.", p_id="p1"))
        assert writer.serialize_body(chapter, nlp) == '<span data-par-id="p1">\nLine one\\\nline two. Next.\n</span>'

    def test_soft_newline_preserved(self, nlp):
        chapter = _chapter(_make_paragraph("First\nline. Second.", p_id="p1"))
        assert writer.serialize_body(chapter, nlp) == '<span data-par-id="p1">\nFirst\nline. Second.\n</span>'

    def test_sentence_trailing_whitespace_normalizes_to_newline_separator(self, nlp):
        chapter = _chapter(_make_paragraph("First sentence. ", "Second.", p_id="p1"))
        body = writer.serialize_body(chapter, nlp)
        assert body == '<span data-par-id="p1">\nFirst sentence.\nSecond.\n</span>'
        assert "\nFirst sentence. \n" not in body

    def test_empty_chapter_has_empty_body(self, nlp):
        assert writer.serialize_body(_chapter(), nlp) == ""

    def test_dirty_chapter_wraps_raw_text_in_single_fresh_span(self, nlp):
        chapter = Chapter(id="c1", title="T")
        chapter.set_text("Dr. Smith arrived. He sat down.")
        body = writer.serialize_body(chapter, nlp)
        spans = re.findall(r'<span data-par-id="([^"]*)">\n([^<]*)\n</span>', body, flags=re.DOTALL)
        assert len(spans) == 1
        assert spans[0][0]
        assert spans[0][1] == "Dr. Smith arrived. He sat down."

    def test_sentence_less_paragraph_splits_with_nlp(self, nlp):
        paragraph = Paragraph(id="p1")
        paragraph.set_text("Foo bar.")
        body = writer.serialize_body(_chapter(paragraph), nlp)
        assert re.fullmatch(r'<span data-par-id="[^"]*">\nFoo bar\.\n</span>', body)

    def test_is_idempotent(self, nlp):
        chapter = _chapter(_make_paragraph("First sentence.", "Second sentence.", p_id="p1"))
        assert writer.serialize_body(chapter, nlp) == writer.serialize_body(chapter, nlp)


class TestRenderChapterMarkdown:
    def test_renders_front_matter_and_body(self, nlp):
        chapter = _chapter(_make_paragraph("Hi.", p_id="p1"))
        assert writer.render_chapter_markdown(chapter, nlp) == (
            "---\nid: c1\ntitle: T\ncategory: Chapter\n---\n\n" '<span data-par-id="p1">\nHi.\n</span>\n'
        )

    def test_renders_front_matter_only_for_empty_chapter(self, nlp):
        assert writer.render_chapter_markdown(_chapter(), nlp) == "---\nid: c1\ntitle: T\ncategory: Chapter\n---\n"

    def test_renders_act_in_front_matter_when_set(self, nlp):
        chapter = _chapter(_make_paragraph("Hi.", p_id="p1"), act="Act I")
        assert writer.render_chapter_markdown(chapter, nlp) == (
            "---\nid: c1\ntitle: T\nact: Act I\ncategory: Chapter\n---\n\n" '<span data-par-id="p1">\nHi.\n</span>\n'
        )

    def test_renders_character_category_in_front_matter_when_set(self, nlp):
        chapter = _chapter(_make_paragraph("Hi.", p_id="p1"), c_id="c1", title="T")
        chapter.category = "Character"
        assert writer.render_chapter_markdown(chapter, nlp) == (
            "---\nid: c1\ntitle: T\ncategory: Character\n---\n\n" '<span data-par-id="p1">\nHi.\n</span>\n'
        )

    def test_default_attrs_omit_empty_act_but_keep_category(self, nlp):
        assert writer.render_chapter_markdown(_chapter(), nlp) == "---\nid: c1\ntitle: T\ncategory: Chapter\n---\n"

    def test_attrs_drive_front_matter_verbatim(self, nlp):
        chapter = _chapter(_make_paragraph("Hi.", p_id="p1"))
        rendered = writer.render_chapter_markdown(chapter, nlp, attrs={"id": "c9", "title": "Other", "author": "Brian"})
        assert rendered == ("---\nid: c9\ntitle: Other\nauthor: Brian\n---\n\n" '<span data-par-id="p1">\nHi.\n</span>\n')

    def test_write_chapter_markdown_writes_rendered_content(self, nlp, tmp_path):
        target = tmp_path / "chapter.md"
        chapter = _chapter(_make_paragraph("Hi.", p_id="p1"))
        writer.write_chapter_markdown(chapter, target, nlp)
        assert target.read_text() == writer.render_chapter_markdown(chapter, nlp)


def _named_sentence(*tokens: tuple[str, str, str], weight: Weight = Weight._) -> Sentence:
    """A sentence from (token id, text, trailing whitespace) tuples, all with *weight*."""
    sentence = Sentence()
    for token_id, text, trailing_ws in tokens:
        sentence.tokens.append(Token(id=token_id, text=text, trailing_ws=trailing_ws, weight=weight))
    return sentence


def _body(sentence: Sentence, names: dict[str, str]) -> str:
    paragraph = Paragraph(id="p1")
    paragraph.sentences.append(sentence)
    body = writer.serialize_body(_chapter(paragraph), None, names=names)
    return body.removeprefix('<span data-par-id="p1">\n').removesuffix("\n</span>")


class TestNameSpans:
    """A character's name is wrapped in a write-only ``<span character="Title">``."""

    def test_a_name_is_wrapped_and_its_trailing_space_stays_outside(self):
        sentence = _named_sentence(("t1", "Jael", " "), ("t2", "waited", ""), ("t3", ".", ""))

        assert _body(sentence, {"t1": "Jael"}) == '<span character="Jael">Jael</span> waited.'

    def test_the_words_of_one_name_share_one_span(self):
        sentence = _named_sentence(("t1", "Jeremiah", " "), ("t2", "Edgar", " "), ("t3", "Adams", " "), ("t4", "spoke", ""))

        assert _body(sentence, {"t1": "Jeremiah", "t2": "Jeremiah", "t3": "Jeremiah"}) == (
            '<span character="Jeremiah">Jeremiah Edgar Adams</span> spoke'
        )

    def test_a_hyphenated_name_is_one_span(self):
        sentence = _named_sentence(("t1", "Jer", ""), ("t2", "-", ""), ("t3", "bear", " "), ("t4", "smiled", ""))

        assert _body(sentence, {"t1": "Jeremiah", "t2": "Jeremiah", "t3": "Jeremiah"}) == (
            '<span character="Jeremiah">Jer-bear</span> smiled'
        )

    def test_adjacent_names_of_different_characters_get_their_own_spans(self):
        sentence = _named_sentence(("t1", "Ian", ""), ("t2", ",", " "), ("t3", "Jael", ""))

        assert _body(sentence, {"t1": "Ian", "t3": "Jael"}) == ('<span character="Ian">Ian</span>, <span character="Jael">Jael</span>')

    def test_the_title_is_escaped(self):
        sentence = _named_sentence(("t1", "Mary", ""))

        assert _body(sentence, {"t1": 'Mary & "Joe"'}) == '<span character="Mary &amp; &quot;Joe&quot;">Mary</span>'

    def test_formatting_nests_inside_the_name_span(self):
        sentence = _named_sentence(("t1", "Hello", " "), ("t2", "Jael", " "), ("t3", "there", ""), weight=Weight.BOLD)

        assert _body(sentence, {"t2": "Jael"}) == (
            '<span style="font-weight: bold">Hello </span>'
            '<span character="Jael"><span style="font-weight: bold">Jael</span></span>'
            '<span style="font-weight: bold"> there</span>'
        )

    def test_a_sentence_without_names_is_written_as_before(self):
        sentence = _named_sentence(("t1", "Jael", " "), ("t2", "waited", ""))

        assert _body(sentence, {"t9": "Jael"}) == "Jael waited"

    def test_render_writes_the_name_spans(self, nlp):
        paragraph = Paragraph(id="p1")
        paragraph.sentences.append(_named_sentence(("t1", "Jael", " "), ("t2", "waited", "")))

        rendered = writer.render_chapter_markdown(_chapter(paragraph), nlp, names={"t1": "Jael"})

        assert '<span character="Jael">Jael</span> waited' in rendered


def _spoken(sentence: Sentence, speakers: dict[str, writer.SpeakerMark], names: dict[str, str] | None = None) -> str:
    paragraph = Paragraph(id="p1")
    paragraph.sentences.append(sentence)
    body = writer.serialize_body(_chapter(paragraph), None, names=names or {}, speakers=speakers)
    return body.removeprefix('<span data-par-id="p1">\n').removesuffix("\n</span>")


class TestSpeakerSpans:
    """A quote's tokens are wrapped in a write-only ``<span speaker="Title" utterance="ID">``."""

    def test_the_quoted_tokens_are_wrapped_and_the_marks_stay_outside(self):
        sentence = _named_sentence(
            ("t0", '"', ""), ("t1", "Hello", ""), ("t2", ",", ""), ("t3", '"', " "), ("t4", "she", " "), ("t5", "said.", "")
        )
        mark = writer.SpeakerMark(title="Mary", utterance_id="u-1")

        assert _spoken(sentence, {"t1": mark, "t2": mark}) == ('&quot;<span speaker="Mary" utterance="u-1">Hello,</span>&quot; she said.')

    def test_whitespace_between_quoted_words_stays_inside_and_after_the_quote_outside(self):
        sentence = _named_sentence(("t0", "Come", " "), ("t1", "here", " "), ("t2", "now", ""))
        mark = writer.SpeakerMark(title="Mary", utterance_id="u-1")

        assert _spoken(sentence, {"t0": mark, "t1": mark}) == '<span speaker="Mary" utterance="u-1">Come here</span> now'

    def test_a_sentences_closing_whitespace_is_left_out_of_the_speaker_span(self):
        """spaCy keeps a non-breaking space as a token of its own, which the quote's range covers."""
        sentence = _named_sentence(("t1", "Wait", ""), ("t2", ".", ""), ("t3", "\u00a0", " "))
        mark = writer.SpeakerMark(title="Mary", utterance_id="u-1")

        assert _spoken(sentence, {"t1": mark, "t2": mark, "t3": mark}) == '<span speaker="Mary" utterance="u-1">Wait.</span>'

    def test_a_name_inside_a_quote_nests_inside_the_speaker_span(self):
        sentence = _named_sentence(("t0", "Hi", " "), ("t1", "John", ""))
        mark = writer.SpeakerMark(title="Mary", utterance_id="u-1")

        assert _spoken(sentence, {"t0": mark, "t1": mark}, {"t1": "John"}) == (
            '<span speaker="Mary" utterance="u-1">Hi <span character="John">John</span></span>'
        )

    def test_an_unknown_speaker_writes_an_empty_title(self):
        sentence = _named_sentence(("t0", "Hi", ""))

        assert _spoken(sentence, {"t0": writer.SpeakerMark(title="", utterance_id="u-1")}) == '<span speaker="" utterance="u-1">Hi</span>'

    def test_the_title_and_id_are_escaped(self):
        sentence = _named_sentence(("t0", "Hi", ""))

        assert _spoken(sentence, {"t0": writer.SpeakerMark(title='Mary & "Jo"', utterance_id="p<1>:a:1")}) == (
            '<span speaker="Mary &amp; &quot;Jo&quot;" utterance="p&lt;1&gt;:a:1">Hi</span>'
        )

    def test_two_quotes_side_by_side_get_a_span_each(self):
        sentence = _named_sentence(("t0", "Yes", " "), ("t1", "No", ""))
        first = writer.SpeakerMark(title="Mary", utterance_id="u-1")
        second = writer.SpeakerMark(title="John", utterance_id="u-2")

        assert _spoken(sentence, {"t0": first, "t1": second}) == (
            '<span speaker="Mary" utterance="u-1">Yes</span> <span speaker="John" utterance="u-2">No</span>'
        )


class TestSceneBreaks:
    def test_a_break_is_written_between_its_paragraphs(self, nlp):
        chapter = _chapter(_make_paragraph("One.", p_id="p1"), _make_paragraph("Two.", p_id="p2"))
        chapter.scene_breaks = [SceneBreak(id="s-1", before_paragraph_id="p2")]

        assert writer.serialize_body(chapter, nlp) == (
            '<span data-par-id="p1">\nOne.\n</span>\n\n<hr data-scene-id="s-1">\n\n<span data-par-id="p2">\nTwo.\n</span>'
        )

    def test_a_break_before_a_paragraph_the_chapter_no_longer_has_is_not_written(self, nlp):
        chapter = _chapter(_make_paragraph("One.", p_id="p1"))
        chapter.scene_breaks = [SceneBreak(id="s-1", before_paragraph_id="gone")]

        assert writer.serialize_body(chapter, nlp) == '<span data-par-id="p1">\nOne.\n</span>'

    def test_a_break_before_the_first_paragraph_is_not_written(self, nlp):
        chapter = _chapter(_make_paragraph("One.", p_id="p1"), _make_paragraph("Two.", p_id="p2"))
        chapter.scene_breaks = [SceneBreak(id="s-1", before_paragraph_id="p1")]

        assert "<hr" not in writer.serialize_body(chapter, nlp)
