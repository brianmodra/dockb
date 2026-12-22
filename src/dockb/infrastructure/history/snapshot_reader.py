"""Parse a markdown snapshot back into model objects."""

from __future__ import annotations

import html
import re
import subprocess
import uuid
from pathlib import Path

from spacy.language import Language

from dockb.exceptions import ChapterMismatchError, SnapshotError
from dockb.infrastructure.markdown import front_matter, layout, scene_breaks
from dockb.infrastructure.markdown import spans as span_markup
from dockb.infrastructure.markdown.manual_speakers import SPEAKERS_ATTR, parse_speakers_attr
from dockb.models.chapter import Chapter
from dockb.models.formatting import FormatRun, LayoutKind, LayoutVariant, slice_runs
from dockb.models.paragraph import Paragraph
from dockb.models.scene_break import SceneBreak
from dockb.models.sentence import Sentence


class SnapshotReader:
    """Read chapter snapshots from markdown files (optionally at a specific git commit)."""

    def __init__(self, base_dir: Path, nlp: Language) -> None:
        self._base_dir = base_dir
        self._nlp = nlp

    def read(self, chapter_id: str, *, commit_id: str | None = None) -> str:
        """Return raw markdown content for *chapter_id*."""
        file_path = f"chapter-{chapter_id}.md"

        if commit_id is not None:
            content = self._git_show(commit_id, file_path)
        else:
            path = self._base_dir / file_path
            if not path.exists():
                raise SnapshotError(f"Snapshot file not found: {path}")
            content = path.read_text()

        return content

    def read_chapter(self, chapter_id: str, *, commit_id: str | None = None) -> Chapter:
        """Read and parse a snapshot into a Chapter model."""
        content = self.read(chapter_id, commit_id=commit_id)
        return self._parse(content, chapter_id)

    def _parse(self, content: str, chapter_id: str) -> Chapter:
        if not content.startswith("---"):
            raise SnapshotError("Snapshot file does not start with YAML front matter")
        try:
            attrs, body = front_matter.parse(content)
        except ChapterMismatchError as exc:
            raise SnapshotError(str(exc)) from exc

        chapter_id_from_file = str(attrs.pop("id", chapter_id))
        title = str(attrs.pop("title", ""))
        extras = attrs

        chapter = Chapter(id=chapter_id_from_file, title=title)
        chapter._snapshot_extras = extras  # pylint: disable=protected-access
        self._read_body(chapter, body)
        return chapter

    def _read_body(self, chapter: Chapter, body: str) -> None:
        """Add the paragraphs and scene breaks of *body* to *chapter*."""
        paragraphs_text = body.strip().split("\n\n") if body.strip() else []
        pending_break: scene_breaks.Marker | None = None
        for para_text in paragraphs_text:
            marker = scene_breaks.read_marker(para_text)
            if marker is not None:
                # A break stands between two paragraphs, so one before the first paragraph is dropped.
                if pending_break is None and chapter.paragraphs:
                    pending_break = marker
                continue
            paragraph, sentences = self._parse_paragraph(para_text.strip())
            if pending_break is not None:
                scene_id = pending_break.scene_id or str(uuid.uuid4())
                chapter.scene_breaks.append(SceneBreak(id=scene_id, before_paragraph_id=paragraph.id))
                pending_break = None
            if sentences:
                paragraph.sentences[:] = sentences
            else:
                paragraph.set_text(para_text.strip())
            chapter.paragraphs.append(paragraph)

    def _parse_paragraph(self, text: str) -> tuple[Paragraph, list[Sentence]]:  # pylint: disable=too-many-locals
        """Parse one paragraph block into a Paragraph and its Sentences.

        The paragraph's UUID is restored from the ``data-par-id`` span attribute;
        one identity span usually wraps the whole paragraph. The span inner text
        minus the structural newlines after the open tag and before the close tag
        is the paragraph text, loose text around the span kept at its position.
        Sentences are then re-derived from the whole paragraph text with spaCy and
        receive freshly generated UUIDs.
        """
        matches = span_markup.find_spans(text)
        if not matches:
            return Paragraph(), self._split_sentences(text)

        parts: list[str] = []
        runs: list[FormatRun] = []
        length = 0
        paragraph_id: str | None = None
        layout_kind: LayoutKind = "normal"
        layout_variant: LayoutVariant = ""
        manual_speakers: list[str] = []
        position = 0
        for match in matches:
            loose = html.unescape(text[position : match.start])
            parts.append(loose)
            length += len(loose)
            tag = match.attrs
            par_id = self._span_attr(tag, "data-par-id")
            if paragraph_id is None and par_id:
                paragraph_id = par_id
                layout_kind, layout_variant = layout.parse_layout(
                    self._span_attr(tag, layout.LAYOUT_KIND_ATTR),
                    self._span_attr(tag, layout.LAYOUT_VARIANT_ATTR),
                    self._span_attr(tag, layout.LEGACY_QUOTE_ATTR),
                )
                manual_speakers = parse_speakers_attr(self._span_attr(tag, SPEAKERS_ATTR))
            inner_text, inner_runs = span_markup.formatting_from_markup(match.inner.strip("\n"))
            parts.append(inner_text)
            runs.extend(span_markup.shift_runs(inner_runs, length))
            length += len(inner_text)
            position = match.end
        parts.append(html.unescape(text[position:]))
        paragraph_text = "".join(parts)
        runs = span_markup.merge_runs(runs)

        if paragraph_id is None:
            paragraph = Paragraph(layout_kind=layout_kind, layout_variant=layout_variant)
        else:
            paragraph = Paragraph(id=paragraph_id, layout_kind=layout_kind, layout_variant=layout_variant, manual_speakers=manual_speakers)
        paragraph.format_runs = runs
        return paragraph, self._split_sentences(paragraph_text, runs)

    @staticmethod
    def _span_attr(tag: str, name: str) -> str | None:
        match = re.search(rf'\b{name}="([^"]*)"', tag)
        if not match:
            return None
        return html.unescape(match.group(1))

    def _split_sentences(self, text: str, format_runs: list[FormatRun] | None = None) -> list[Sentence]:
        """Split *text* into Sentence objects using spaCy sentence boundaries.

        Newlines are never sentence delimiters: a mid-sentence newline stays inside
        the sentence's text, and a backslash-newline hard break is preserved. Each
        sentence keeps the whitespace up to the next sentence so that
        ``Chapter.get_text()`` reproduces the file byte-for-byte.
        """
        spans = list(self._nlp(text).sents)
        sentences = []
        for idx, span in enumerate(spans):
            end = spans[idx + 1].start_char if idx + 1 < len(spans) else len(text)
            sentence_text = text[span.start_char : end]
            if sentence_text.strip():
                sentence = Sentence(text=sentence_text)
                sentence.format_runs = slice_runs(format_runs or [], span.start_char, end)
                sentences.append(sentence)
        return sentences

    def list_commits(self, chapter_id: str, *, limit: int = 20, offset: int = 0) -> list[dict[str, str]]:
        """Return commit history for a chapter's snapshot file.

        Returns a list of ``{"commit_id": ..., "datetime": ...}`` dicts in
        reverse chronological order (most recent first).
        """
        file_path = f"chapter-{chapter_id}.md"
        try:
            result = subprocess.run(
                ["git", "log", f"--skip={offset}", f"--max-count={limit}", "--format=%H %aI", "--", file_path],
                cwd=str(self._base_dir),
                capture_output=True,
                text=True,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            if "does not have any commits yet" in (exc.stderr or ""):
                return []
            raise SnapshotError(f"git log failed: {exc.stderr.strip()}") from exc

        commits = []
        for line in result.stdout.strip().splitlines():
            if not line.strip():
                continue
            parts = line.split(" ", 1)
            if len(parts) == 2:
                commits.append({"commit_id": parts[0], "datetime": parts[1]})
        return commits

    def _git_show(self, commit_id: str, file_path: str) -> str:
        try:
            result = subprocess.run(
                ["git", "show", f"{commit_id}:{file_path}"],
                cwd=str(self._base_dir),
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout
        except subprocess.CalledProcessError as exc:
            raise SnapshotError(f"git show failed: {exc.stderr.strip()}") from exc
