# Markdown Format

## Executive Summary

This note describes the markdown format of one chapter file: a short header, then a body the system can recognise again later. Import, history and change detection all use this one format, so they cannot drift apart. The header (front matter) carries the chapter's identity, a character chapter's name parts, and a manuscript chapter's point-of-view character by title. The body wraps every paragraph in an identity span. A scene break is an `<hr data-scene-id="...">` line between two paragraphs, and a rule the writer types on its own line becomes one. Inline formatting is a nested `<span style="...">`, and readers scan outermost spans, so a nested closing tag never ends a paragraph.

A paragraph span carries two kinds of attribute. Source attributes are the writer's own and are read back: the quote layout, and `data-speakers`, the writer's speaker corrections. Derived attributes and spans come from the graph and every reader ignores them: `data-mentions`, the `<span character>` around a character's name, and the `<span speaker utterance>` around each quote. A legacy `data-quote-type` is still read.

It does not talk to the database. Whoever calls it loads the chapter first, then asks this package to read or write the text.

## Front matter

A chapter file may open with a YAML front-matter block delimited by `---` lines:

```
---
id: c-1
title: Chapter 1
---

<span data-par-id="p-1">
First sentence.
Second sentence.
</span>
```

`front_matter` exposes three helpers on a chapter file's full text:

- `parse(content)` -> `(attrs, body)`. With no opening `---` there is no front matter (`attrs` empty,
  `body` the whole content); otherwise `attrs` is the parsed mapping and `body` is everything after
  the closing `---` line. A block that is opened but never closed, or whose YAML is not a mapping,
  raises `ChapterMismatchError`; a block whose YAML does not parse raises `DocumentFormatError`. The
  second is its own type so a reader of an uploaded document can tell a malformed file from a
  fault of its own, and answer the caller for it rather than surfacing a YAML parser error.
- `render(attrs)` -> a complete delimited block.
- `merge(content, updates)` -> `content` with `updates` merged into its front matter, body
  untouched and existing attribute positions kept (new keys appended); a file with no front matter
  gets a block prepended.

A `Character` chapter's front matter also carries who the character is —
`first_name`, `surname`, `middle_names` (a list), `nicknames` (a list), `age`
(an integer), `location`, and `gender` (`male` or `female`) — hand-maintained, and mirrored onto the graph
node. A manuscript chapter may carry `pov: <character title>`, naming the
character chapter whose point of view it is written from; the graph stores that
POV as the character chapter's **id** and the file keeps the **title**.

History snapshots always carry front matter; `SnapshotReader` enforces that by rejecting content
that does not start with `---` (wrapping the parser's `ChapterMismatchError` as `SnapshotError`).
The import path treats missing front matter as a new chapter instead.

## Writing a chapter file

The writer turns a chapter model into a chapter file. `nlp` is accepted for
signature compatibility but is not used: the writer never sentence-splits. A
paragraph with sentences is written as a single identity span holding its
sentences, one per line; a paragraph (or a `dirty` chapter's blank-line block)
without sentences is wrapped raw into a fresh-id span. Paragraphs are separated
by blank lines:

```
<span data-par-id="p-1">
First sentence.
Second sentence.
</span>

<span data-par-id="p-2">
Next paragraph.
</span>
```

Rendering rules:

- Every paragraph is exactly one `<span data-par-id>` element. The newlines
  after the open tag and before the close tag are structural, not content; the
  parser strips them.
- A quoted paragraph (`layout_kind="quoted"`, `layout_variant` `reading` or
  `writing`) writes both `data-layout-kind="quoted"` and
  `data-layout-variant` on that span; a normal paragraph writes neither
  attribute, so an unquoted paragraph renders byte-for-byte as it did before
  layouts existed. The reader takes the layout from the first `data-par-id`
  span of the block and still accepts a legacy `data-quote-type` (`reading` or
  `writing` maps to a quoted layout; absent or empty maps to normal).
- A paragraph with valid MENTIONS writes `data-mentions` as a comma-separated,
  HTML-escaped list of the mentioned characters' chapter titles. It is derived
  from the graph, omitted when empty, and ignored by every reader and change
  detector, so a hand edit cannot turn it into prose or a graph change.
- A paragraph with manual speaker corrections writes `data-speakers` as a
  comma-separated, HTML-escaped list of `ordinal:Title@hash` entries, such as
  `data-speakers="1:Mary@3fa2,3:Jeremiah Adams@9c01"`. Unlike `data-mentions` it is
  source data: readers parse it into the paragraph's `manual_speakers`, and a
  change to it alone is a change to the paragraph. Its meaning is specified in
  `src/dockb/services/README_utterances.md`.
- A character's name is wrapped in `<span character="Title">`, the
  HTML-escaped title of the character chapter its tokens are linked to by
  NAMES (see `src/dockb/services/README_mentions.md`). The writer is given the
  token ids mapped to titles; consecutive tokens naming the same character
  share one span, and the whitespace after the name stays outside it. Inline
  formatting nests inside the name span, so a formatting run that crosses a
  name's edge is written as two spans that readers merge again. Like
  `data-mentions`, it is derived from the graph and every reader treats it as
  plain text.
- The tokens of a quote are wrapped in `<span speaker="Title" utterance="ID">`:
  the HTML-escaped title of its chosen speaker, empty when unresolved, and the
  utterance's id (see `src/dockb/services/README_utterances.md`). A quote over
  several sentence lines gets one span per line with the same `utterance`. The
  writer is given the token ids mapped to speaker and utterance, as it is for
  names. It is derived like the `character` span, written by the same
  refreshes, treated as plain text by every reader, and dropped by the editor
  on save; a `character` span inside a quote nests inside it. Unlike
  `data-speakers`, a hand edit of it changes nothing.
- A paragraph with sentences emits one rstripped sentence per line.
- A paragraph without sentences, and a `dirty` chapter's blank-line block, is
  wrapped as raw text in a **fresh-id** span (a paragraph id is never reused);
  the original paragraph id is written only for paragraphs that have sentences
  of their own.
- Sentence text is HTML-escaped; a backslash-newline hard break survives because
  the writer does not re-split text. Where two lines of an edited paragraph are
  read as one sentence, the newline between them becomes a space.
- Runs of consecutive tokens with the same formatting are wrapped in one
  `<span style="...">` inside the paragraph span. The declaration list uses
  `font-style`, `font-weight`, `font-family`, `font-size` and `text-decoration`
  only for attributes that are set; an unformatted run writes no span, so unformatted
  output stays byte-identical. A span includes its tokens' trailing whitespace,
  but no span, of formatting, name or speaker, includes the whitespace that ends
  the sentence.
  Style values and sizes are validated by the model, then written directly.
- The reader treats nested spans as markup: their text stays in the paragraph,
  and nested tags never end the outer identity span. An inner span's `style`
  attribute becomes a formatting run over the visible paragraph text, with
  offsets after tag stripping and HTML unescaping; adjacent equal runs merge.
  The reader takes `font-style: underline` as `text-decoration: underline`, so
  a file written before underline became a decoration still reads underlined.
- A scene break is written as `<hr data-scene-id="ID">` on a line of its own, a
  block between the two paragraphs it separates. The chapter keeps each break
  as the paragraph it stands before, because a scene starts at its break; a
  break before the first paragraph, or before one the chapter no longer has, is
  not written.
- Readers also take a typed rule as a scene break with a fresh id: a line of
  three or more `-`, `*` or `_`, with spaces allowed between them (`---`,
  `***`, `___`, `* * *`, `-----`), and `<hr>` without an id. Such a line inside
  a paragraph splits it: the first part with text keeps the paragraph's id and
  its `data-speakers`, which count that paragraph's quotes, and every part keeps
  the layout. A break before the first paragraph or after the last is dropped,
  and breaks with no paragraph between them are one break, the first. The
  front-matter fence is not a break, because only the body is read for them.
- The front matter is `attrs` verbatim when given, else the chapter's own identity
  (`render_chapter_markdown`). The front-matter block and body are joined by a blank
  line; an empty chapter renders as the block alone.

`SnapshotWriter` (history) feeds `{id, title, **chapter.model_extra}` as `attrs`; the import
write-back feeds the file's existing attributes plus the chapter's identity. The reader
and the change detector never write.
