"""Serialize a Chapter into the canonical span-form markdown."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby, islice
from pathlib import Path

from spacy.language import Language

from dockb.infrastructure.markdown import front_matter, layout, scene_breaks, spans
from dockb.infrastructure.markdown.manual_speakers import render_speakers_attr
from dockb.models.chapter import Chapter
from dockb.models.formatting import UNSET_FORMAT_KEY, FormatKey, FormatRun, LayoutKind, LayoutVariant
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token


@dataclass(frozen=True)
class SpeakerMark:
    """The derived speaker span a quote's tokens are wrapped in: its speaker's title, empty when unknown, and its utterance."""

    title: str
    utterance_id: str


def serialize_body(
    chapter: Chapter,
    _nlp: Language | None,
    mentions: Mapping[str, str] | None = None,
    names: Mapping[str, str] | None = None,
    speakers: Mapping[str, SpeakerMark] | None = None,
) -> str:
    """Serialize *chapter*'s text as one id-span per paragraph, blank-line separated.

    A ``dirty`` chapter keeps its raw text: each blank-line block becomes a fresh
    id-span paragraph. Otherwise every paragraph is a single ``data-par-id`` span
    holding its sentences, one per line, and each scene break is a rule line before the paragraph it
    belongs to. *mentions* maps paragraph ids to the
    comma-separated character titles written as ``data-mentions``. *names* maps
    token ids to the title of the character whose name they spell, written as
    ``<span character="Title">`` around the name. *speakers* maps quoted token
    ids to their quote's speaker mark, written as ``<span speaker utterance>``
    around the quoted words.
    """
    if chapter.dirty:
        blocks = [_serialize_plain_text(block) for block in chapter.text.split("\n\n")]
    elif chapter.paragraphs:
        blocks = [
            serialize_paragraph_at(chapter, position, mentions=mentions, names=names, speakers=speakers)
            for position in range(len(chapter.paragraphs))
        ]
    else:
        blocks = []
    return "\n\n".join(block for block in blocks if block)


def serialize_paragraph_at(  # pylint: disable=too-many-arguments
    chapter: Chapter,
    position: int,
    *,
    mentions: Mapping[str, str] | None = None,
    names: Mapping[str, str] | None = None,
    speakers: Mapping[str, SpeakerMark] | None = None,
    sentence_count: int | None = None,
) -> str:
    """The paragraph at *position*, after the scene break that stands before it; empty when neither has any text.

    *sentence_count* keeps only that many of the paragraph's leading sentences.
    """
    paragraph = chapter.paragraphs[position]
    # A break stands between two paragraphs, so none is written before the first.
    breaks = [scene for scene in chapter.scene_breaks if position and scene.before_paragraph_id == paragraph.id]
    blocks = [scene_breaks.render(scene.id) for scene in breaks[-1:]]
    blocks.append(_serialize_paragraph(paragraph, mentions, names, speakers, sentence_count=sentence_count))
    return "\n\n".join(block for block in blocks if block)


def render_chapter_markdown(  # pylint: disable=too-many-arguments
    chapter: Chapter,
    nlp: Language | None,
    attrs: dict[str, object] | None = None,
    *,
    mentions: Mapping[str, str] | None = None,
    names: Mapping[str, str] | None = None,
    speakers: Mapping[str, SpeakerMark] | None = None,
) -> str:
    """Render *chapter* as a complete markdown file: front matter block plus body.

    *attrs* becomes the front matter; it defaults to the chapter's own ``id``
    and ``title`` (plus ``act`` when set and ``category`` always), joined by the
    chapter's character properties when it has any. *mentions* becomes
    ``data-mentions`` on the matching paragraph spans, and *names* the
    ``<span character>`` around each character name, and *speakers* the
    ``<span speaker>`` around each quote. The body is
    appended after a blank
    line (or omitted entirely when the chapter has no text), mirroring the
    history snapshot format.
    """
    if attrs is not None:
        front_attrs = dict(attrs)
        front_attrs.update(character_front_matter(chapter))
    else:
        front_attrs = {"id": chapter.id, "title": chapter.title}
        if chapter.act:
            front_attrs["act"] = chapter.act
        front_attrs["category"] = chapter.category
        front_attrs.update(character_front_matter(chapter))
    body = serialize_body(chapter, nlp, mentions=mentions, names=names, speakers=speakers)
    parts = [front_matter.render(front_attrs)]
    if body:
        parts.append("\n")
        parts.append(body)
        parts.append("\n")
    return "".join(parts)


def character_front_matter(chapter: Chapter) -> dict[str, object]:
    """The chapter's character properties as front matter, only those that are set.

    A manuscript chapter has none of them set, so its front matter stays
    byte-for-byte what it always was.
    """
    props: dict[str, object] = {}
    if chapter.first_name:
        props["first_name"] = chapter.first_name
    if chapter.surname:
        props["surname"] = chapter.surname
    if chapter.middle_names:
        props["middle_names"] = list(chapter.middle_names)
    if chapter.nicknames:
        props["nicknames"] = list(chapter.nicknames)
    if chapter.age is not None:
        props["age"] = chapter.age
    if chapter.location:
        props["location"] = chapter.location
    if chapter.gender:
        props["gender"] = chapter.gender
    return props


def write_chapter_markdown(
    chapter: Chapter,
    path: str | Path,
    nlp: Language | None,
    attrs: dict[str, object] | None = None,
    mentions: Mapping[str, str] | None = None,
) -> None:
    """Write *chapter*'s rendered markdown to *path*, overwriting it."""
    Path(path).write_text(render_chapter_markdown(chapter, nlp, attrs=attrs, mentions=mentions), encoding="utf-8")


def _serialize_paragraph(
    paragraph: Paragraph,
    mentions: Mapping[str, str] | None = None,
    names: Mapping[str, str] | None = None,
    speakers: Mapping[str, SpeakerMark] | None = None,
    *,
    sentence_count: int | None = None,
) -> str:
    """Serialize one paragraph as a single identity span around its sentence lines."""
    if not paragraph.sentences:
        return _serialize_plain_text(
            paragraph.get_text(),
            layout_kind=paragraph.layout_kind,
            layout_variant=paragraph.layout_variant,
        )
    lines = [
        _serialize_sentence(sentence, names or {}, speakers or {}).rstrip()
        for sentence in islice(paragraph.sentences, sentence_count)
        if sentence.get_text().strip()
    ]
    if not lines:
        return ""
    return _paragraph_span(
        paragraph.id,
        "\n".join(lines),
        layout_kind=paragraph.layout_kind,
        layout_variant=paragraph.layout_variant,
        mentions=(mentions or {}).get(paragraph.id, ""),
        manual_speakers=paragraph.manual_speakers,
        escape=False,
    )


def _serialize_sentence(sentence: Sentence, names: Mapping[str, str], speakers: Mapping[str, SpeakerMark]) -> str:
    """Serialize a sentence, wrapping quotes, character names and runs of equally formatted tokens."""
    if not sentence.tokens:
        return _serialize_transient_runs(sentence.get_text(), sentence.format_runs)
    named = any(str(token.id) in names or str(token.id) in speakers for token in sentence.tokens)
    if not named and not any(token.format_key() != UNSET_FORMAT_KEY for token in sentence.tokens):
        return html.escape(sentence.get_text(), quote=True)
    return _serialize_tokens(list(sentence.tokens), names, speakers)


_Piece = tuple[SpeakerMark | None, str | None, str, FormatKey]


def _serialize_tokens(tokens: list[Token], names: Mapping[str, str], speakers: Mapping[str, SpeakerMark]) -> str:
    """Render *tokens* as speaker spans holding name spans holding formatting spans.

    A token's trailing whitespace belongs to its quote, or its name, only when
    the next token is in the same one, so the space after a quote or a name
    stays outside its span.
    """
    pieces: list[_Piece] = []
    for index, token in enumerate(tokens):
        speaker = speakers.get(str(token.id))
        title = names.get(str(token.id))
        pieces.append((speaker, title, token.text, token.format_key()))
        if token.trailing_ws:
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            pieces.append((*_spans_shared_with(following, speaker, title, names, speakers), token.trailing_ws, token.format_key()))
    pieces = _without_closing_whitespace(pieces)
    parts: list[str] = []
    for speaker, group in groupby(pieces, key=lambda piece: piece[0]):
        rendered = _render_named([(title, text, key) for _speaker, title, text, key in group])
        if speaker is None:
            parts.append(rendered)
        else:
            title_attr = html.escape(speaker.title, quote=True)
            utterance_attr = html.escape(speaker.utterance_id, quote=True)
            parts.append(f'<span speaker="{title_attr}" utterance="{utterance_attr}">{rendered}</span>')
    return "".join(parts)


def _without_closing_whitespace(pieces: list[_Piece]) -> list[_Piece]:
    """*pieces* without the whitespace that ends the sentence, which a span's closing tag would hide from the line's own trim."""
    kept = list(pieces)
    while kept and not kept[-1][2].strip():
        kept.pop()
    if kept:
        speaker, title, text, key = kept[-1]
        kept[-1] = (speaker, title, text.rstrip(), key)
    return kept


def _spans_shared_with(
    following: Token | None,
    speaker: SpeakerMark | None,
    title: str | None,
    names: Mapping[str, str],
    speakers: Mapping[str, SpeakerMark],
) -> tuple[SpeakerMark | None, str | None]:
    """The quote and name a token's trailing whitespace belongs to: those the next token is also in."""
    following_speaker = speakers.get(str(following.id)) if following is not None else None
    following_title = names.get(str(following.id)) if following is not None else None
    shared_speaker = speaker if following_speaker == speaker else None
    shared_title = title if following_title == title and shared_speaker == speaker else None
    return shared_speaker, shared_title


def _render_named(pieces: list[tuple[str | None, str, FormatKey]]) -> str:
    """Render text pieces, one name span per run of tokens naming the same character."""
    parts: list[str] = []
    for title, group in groupby(pieces, key=lambda piece: piece[0]):
        rendered = _render_formatted([(text, key) for _title, text, key in group])
        parts.append(rendered if title is None else f'<span character="{html.escape(title, quote=True)}">{rendered}</span>')
    return "".join(parts)


def _render_formatted(pieces: list[tuple[str, FormatKey]]) -> str:
    """Render text pieces, one formatting span per run of equal formatting."""
    return "".join(_render_run("".join(text for text, _key in group), key) for key, group in groupby(pieces, key=lambda piece: piece[1]))


def _serialize_transient_runs(text: str, runs: list[FormatRun]) -> str:
    """Render text with formatting runs when it has no tokens to group."""
    parts: list[str] = []
    position = 0
    for run in runs:
        start = max(position, min(run.start, len(text)))
        end = max(start, min(run.end, len(text)))
        if start > position:
            parts.append(html.escape(text[position:start], quote=True))
        if end > start:
            parts.append(_render_run(text[start:end], run.format_key()))
        position = end
    parts.append(html.escape(text[position:], quote=True))
    return "".join(parts)


def _render_run(text: str, key: FormatKey | None) -> str:
    escaped = html.escape(text, quote=True)
    if key is None or key == UNSET_FORMAT_KEY:
        return escaped
    return f'<span style="{spans.render_style(key)}">{escaped}</span>'


def _serialize_plain_text(text: str, layout_kind: LayoutKind = "normal", layout_variant: LayoutVariant = "") -> str:
    """Wrap span-free text in a fresh-id paragraph identity span."""
    if not text.strip():
        return ""
    return _paragraph_span(str(Paragraph().id), text, layout_kind=layout_kind, layout_variant=layout_variant)


def _paragraph_span(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    paragraph_id: str,
    text: str,
    layout_kind: LayoutKind = "normal",
    layout_variant: LayoutVariant = "",
    mentions: str | None = None,
    manual_speakers: Sequence[str] = (),
    escape: bool = True,
) -> str:
    par_id = html.escape(paragraph_id, quote=True)
    escaped = html.escape(text, quote=True) if escape else text
    layout_attrs = layout.render_layout_attributes(layout_kind, layout_variant)
    mention_attrs = f' data-mentions="{html.escape(mentions, quote=True)}"' if mentions else ""
    speaker_attrs = render_speakers_attr(manual_speakers)
    return f'<span data-par-id="{par_id}"{mention_attrs}{speaker_attrs}{layout_attrs}>\n{escaped}\n</span>'
