# Exporting a manuscript

## Executive Summary

DockB exports one chapter, several chapters or a whole book as a file that can be sent to a
publisher. The writer picks a template, which holds everything about the look of the pages: paper,
margins, fonts, spacing, how chapters are headed, the title page and the running header. Writers
keep a list of their own templates, because publishers ask for different things. They can look at
sample pages while changing a template, and at the finished file before saving it.

The first format is Microsoft Word (`.docx`). A template says nothing that belongs to Word alone, so
the same template can serve later formats.

## Goals

- The exported file can be sent to a publisher without being fixed up in Word first.
- Matching a different publisher's guidelines means choosing or editing a template, never editing
  the manuscript.
- Each kind of text is a named Word style, so a publisher can restyle the whole file at once.
- Adding a format does not mean rewriting the rules for numbering, headings or title pages.

## Out of scope

- Formats other than `.docx`.
- Uploading a publisher's Word file as a template.
- A preview that updates while the writer edits the manuscript or a template.
- A preview with exactly the same page breaks, page numbers or page count as Word.
- Exporting while offline.
- Table of contents, dedication, footnotes and images.
- Chapter numbers spelled out in a language other than English.

An export must never drop or alter the writer's words without saying so. A chapter that cannot be
read stops the whole export with a message naming that chapter.

## What is exported

The writer chooses a scope:

| Scope | Title page | Running header | Chapter numbers |
| --- | --- | --- | --- |
| Whole document | If the template has one | Yes | Position in the book |
| Chosen chapters (one or more) | Never | Yes | Position in the book |

- Choosing every chapter by hand is still "chosen chapters", so it has no title page.
- Chapters come out in document order, whatever order they were ticked in.
- `Character` chapters are never exported and are not offered. The server refuses their ids.
- A document with no other chapters cannot be exported.
- Act names are not printed.
- Page numbers start at 1 on the first page of the first exported chapter. The title page has no
  number and no running header. Prologue and Epilogue pages are numbered like any others.

### Chapter headings

A stored title such as `Setup 8` is a working label, so the heading is built from the template.

A chapter's number is its position among the document's numbered chapters. The number inside the
stored title is ignored, because those numbers can have gaps. In a book whose titles run
`Prologue 0`, `Opening 1`, `Opening 2`, `Opening 3`, `Opening 4`, `Setup 5`, then `Setup 8`, the chapter `Setup 8` is the sixth numbered
chapter and is headed "Chapter Six". It keeps that number when it is exported alone.

A chapter's name is its stored title up to its sequence number, found with `find_chapter_number`,
with trailing spaces, dashes and colons removed. `Break Into 3 - 53` is named `Break Into 3`. A title
with no sequence number is its own name, and so is a title that is only a number.

A chapter named `Prologue` or `Epilogue`, ignoring case, is headed by that word alone and is not
counted. Every other chapter is counted.

| Setting | Choices | Standard manuscript |
| --- | --- | --- |
| Label | Any text, may be empty | `Chapter` |
| Number | Digits, words, none | Words |
| Name | Shown or hidden | Hidden |
| Name position | Same line, or on the next line | Same line |
| Capitals | As written, or all capitals | As written |

On the same line, `: ` separates the name from whatever comes before it. A template must show the number
or the name, so that no chapter goes without a heading.

### Text

The words come from the saved chapter files, not from the graph. The graph's tokens have their quote
marks re-paired by position, which can turn some the wrong way round.

- Sentence lines inside a paragraph are joined by a space. A line ending in a backslash is a line
  break inside the paragraph, and the backslash is not printed.
- Quote marks, dashes and apostrophes are exported exactly as the writer typed them, unless the
  template converts dialogue quotes.
- A template can convert dialogue quotes to single or double. `find_dialogue` decides what is dialogue,
  run on the text from the chapter files, because the files do not mark dialogue themselves. A quote
  whose `data-speakers` entry says it is not dialogue is left as typed.
- The document's **Dialogue uses** setting says whether its dialogue is typed in single or double
  quotes, as described in [Dialogue in single or double
  quotes](src/dockb/services/README_dialogue_quotes.md). It says how to read the manuscript; the
  template says how to print it.
- Quotes nested inside converted dialogue get the other kind, but only where both of their marks are
  found. Apostrophes never change. Curly marks stay curly and straight marks stay straight.
- Speaker marks, character marks, mentions, ids and front matter are never exported.
- Control characters that a Word file cannot hold are removed.
- A backslash at the very end of a paragraph is dropped, because there is nothing to break before.
- Bold, italic and underline are always kept.
- Monospace and text size are kept only if the template says so, because many publishers want a
  single font. A size in `em` is relative to the size of the paragraph's own style.
- A scene break becomes a paragraph holding the template's marker. An empty marker gives a blank line.

## Templates

### Settings

**General:** line spacing, a multiple of the font's height or exact points. It is the same for every kind
of paragraph, so that the lines of a page stay in step. A chapter heading too tall for an exact spacing
gets single spacing instead, because Word would cut off its letters.

**Page:** paper (A4, US Letter, or a custom width and height), four margins, and whether each chapter
starts on a new page.

**Text styles:** each of these has the full set of properties below.

| Style | Used for |
| --- | --- |
| Body | Ordinary paragraphs |
| First paragraph | The paragraph after a chapter heading or scene break |
| Quote, reading | Paragraphs laid out as a reading quote |
| Quote, writing | Paragraphs laid out as a writing quote |
| Chapter heading | Headings |
| Scene break | The scene-break marker |

Properties: font, size, bold, italic, underline, alignment, first-line indent, left and right indent, space before and space after. A quote keeps its
quote style even when it comes straight after a heading or scene break.

**Drop cap:** a large first letter on the paragraph that follows a chapter heading.

| Setting | Choices |
| --- | --- |
| Position | None, in the paragraph, or in the margin |
| Height | 2 to 10 lines of the paragraph's text; 3 when first turned on |
| Font | The paragraph's font, or another one |
| Gap to the text | A length; 0 when first turned on |

- The height is in lines because the letter has to line up with whole lines of text, whatever size the
  text is.
- A paragraph after a scene break never has a drop cap, although it uses the First paragraph style.
- An opening quote mark is enlarged together with the letter after it.
- There is no drop cap when the paragraph has a quote style, or does not start with a letter or digit
  after any opening quote mark.
- A paragraph with a drop cap has no first-line indent.
- The letter keeps the writer's bold, italic and underline.

Word stores the enlarged letter as a paragraph of its own, so a search or a conversion can see "The" as
"T" and "he". The form says that drop caps suit finished pages better than submissions.

**Chapter headings:** the settings in the [Chapter headings](#chapter-headings) table.

**Text options:** dialogue quotes (as typed, single or double), the scene-break marker, whether to keep
monospace and sizes, and the font used for monospace.

**Title page:** on or off, whether it shows contact details, and whether it shows the word count,
rounded to the nearest 100 or 1,000 or exact. A count that would round to 0 is shown exactly.

**Running header:** on or off, top or bottom of the page, alignment, and its text. The text may use
`{name}`, `{title}`, `{TITLE}` (capitals) and `{page}`. Any other name in braces is refused when the
template is saved. When there is no name to show, the text between `{name}` and the next placeholder is
left out too, or the text before it when `{name}` comes last, so that no separator is left over.

Lengths are stored in millimetres and type sizes in points. The form can show lengths in millimetres
or inches.

#### Template preview

The template form has a **Preview** button. It shows sample pages read-only, using the settings in the
form as they stand, so the writer can judge a change before saving it. Settings that would be refused
on saving are refused here with the same message.

The preview has two tabs:

- **Title** shows the title page. The tab is hidden when the template's title page is off. An empty
  contact detail shows a placeholder such as "Legal name", so that the layout can be judged. An
  exported file never contains placeholders.
- **Chapter** shows the chapter selected in the editor. If none is selected, or a `Character` chapter
  is, it shows the document's first chapter that can be exported. The heading and running header are
  the ones the chapter would have in an export.

**Preview** is disabled offline, when no document is open, and when the document has no chapter that
can be exported. It carries the same note about page breaks as the [export preview](#export-preview).

### Standard manuscript

DockB supplies one read-only template, `Standard manuscript`. It cannot be edited or deleted, so
there is always a working template to export with or to copy.

| Setting | Value |
| --- | --- |
| Line spacing | Double |
| Paper and margins | A4, 25.4 mm on all sides |
| Body | Times New Roman 12 pt, left aligned, 12.7 mm first-line indent, no space between paragraphs |
| First paragraph | As body |
| Drop cap | None |
| Quotes | As body, with a 12.7 mm left and right indent and no first-line indent |
| Chapter heading | Body font, centred, new page, 72 pt before and 24 pt after |
| Scene break | `#`, centred |
| Dialogue quotes | As typed |
| Monospace and sizes | Not kept |
| Title page | On, with contact details and the word count to the nearest 1,000 |
| Running header | Top right, `{name} / {TITLE} / {page}` |

### The writer's templates

A new template is always a copy of an existing one. A writer can rename, edit, copy and delete their
own templates. Names are unique within an account, ignoring case, and no template can take the name
of the built-in one. Templates belong to the account and work with any of its documents. The export
dialog preselects the template last used for that document, or `Standard manuscript` if there is none
or it has been deleted.

## Details about the writer and the book

These are kept outside templates, so that changing a template cannot lose them and an address is
typed only once.

- **Per account:** legal name, address, email and phone. The email is separate from the sign-in
  address.
- **Per document:** the byline, stored in the document's existing `author`, and the name used in the
  running header. The header name defaults to the last word of the byline and can be changed, because
  surnames such as "van der Berg" have more than one word.

When the document's `author` is empty or is the account's username, as it may be after an import, the
legal name is the byline instead, and the export dialog says so. Any other author is a name the writer
chose, perhaps a pen name, and is never replaced. The document itself is not changed.

The dialog warns when there is no legal name to use either, and when a title page that shows contact
details has none to show. The writer can export anyway, and empty details leave no blank lines.

Contact details are never written to logs.

## What the writer sees

**File → Export…** opens the dialog with **Whole document** and every chapter ticked. **Export…** in a chapter's context
menu opens it with that chapter ticked. It is not offered on `Character` chapters. Both are disabled
offline.

```
Export "Linchpin"
  [ ] Whole document
        [ ] Prologue 0         Prologue
        [x] Opening 1          Chapter One
        [x] Setup 8            Chapter Six
  Template  [ Standard manuscript  v ]   Edit templates…
  Format    [ Word (.docx)         v ]
                       [Cancel]  [Preview]  [Export]
```

Ticking **Whole document** ticks every chapter. Unticking it goes back to the chapters that were ticked
before, or to none, for as long as the dialog is open. Unticking a chapter unticks **Whole document**.

The right-hand column shows the heading each chapter will get with the chosen template.

**Settings → Export templates…** lists the templates with New, Edit, Copy and Delete. The form groups
settings as they are grouped above. **Settings → Document…** gains the byline and header name, but not
the contact details, which belong to the account.

**Settings** in the user menu gains a **Contact details…** button, which opens a dialog for the legal
name, address, email and phone. The button is disabled offline. **Done** in that dialog saves the
details straight away and **Cancel** leaves them as they were, so **Cancel** in **Settings** does not undo them.

Unsaved edits to the open chapter are saved before an export or a preview starts. If that save fails,
nothing is exported or previewed. **Cancel** while the file is being built saves nothing.

The file is named after the document, with the exported chapter's heading added when only one chapter
was chosen: `Linchpin.docx`, `Linchpin - Chapter Six.docx`, or `Linchpin - chapters.docx` for
several. Characters that a file name cannot hold are replaced by a space. The file is saved as a browser
download, which opens a save dialog in the Electron app.

### Export preview

**Preview** builds the file with the dialog's current choices and shows it read-only, with **Back** and
**Export**. **Back** returns to the dialog with its choices unchanged. **Export** saves the file that is
being shown, without building it again, so the writer gets exactly what they checked.

The preview shows fonts, spacing, indents, headings, margins, the title page and the running header.
Text that fills a page goes on to the next one, so each page has the template's size. It carries the
note "Page breaks and page numbers may differ in Word", because Word may fit a line more or less on a
page.

An export that would be refused or stopped gives the same message when previewed. If the file is built
but cannot be displayed, the preview says so and **Export** still works.

### Title page

The title page follows the usual manuscript layout:

```
Legal name                            about 95,000 words
Address
Email
Phone


                        LINCHPIN
                       by  Byline
```

The word count is the sum of the `word_count` of the document's chapters without its `Character`
chapters, as the message panel shows it. The count in **File → Info** includes character notes, which a
publisher does not receive.

## How it is built

The backend builds the file in two steps:

1. **Plan.** The chosen chapters, template, document details and contact details become a
   format-neutral plan: an optional title page, a running header, and a list of headings, styled
   paragraphs and scene breaks. Every rule in this document about scope, numbering and headings is
   applied here.
2. **Write.** A format writer turns the plan into bytes. The Word writer uses `python-docx` and does
   not know about chapters, acts or accounts.

Word is written directly rather than converted from another format, because a converter controls the
style names, headers and page numbering that publishers look at.

The Word writer uses Word's own `Heading 1` for chapter headings, so they appear in Word's navigation
pane, and named paragraph styles for the rest. Template settings go on the styles, and only the
writer's inline formatting goes on the text itself. The page number is a Word field. Fonts are named
and not embedded, so a computer without the font shows a substitute.

A drop cap is Word's own kind, a framed paragraph with a named `Drop Cap` style, so it can be changed in
Word. The plan says which characters are enlarged, and the Word writer works out the point size from
the height in lines. Fonts differ in shape, so the letter may line up slightly less well in some.

The export holds the document's shared lock while it reads, so a rename or renumber cannot move files
partway through. It takes the lock once for all chapters, because a waiting rename would block a second
request for it and neither would finish. A chapter whose file does not exist yet has it written from the
graph first, as opening the chapter does.

### Showing the preview

The export preview uses the same request as **Export**. The template preview has its own request,
because it needs settings that are not saved yet and a title page without the whole document. Both
build the file with the same plan and Word writer, so there is no second set of layout rules to keep
in step.

The frontend renders the returned bytes with `docx-preview`, which is loaded only when a
preview is opened. Its output goes in a container of its own, so that the document's styles and the
editor's styles do not affect each other.

`docx-preview` shows a drop cap in the paragraph but ignores the margin position, so the frontend adds
its own CSS to place that one. The frontend also sets the height of both kinds from the template's number
of lines, because `docx-preview` makes them higher than Word does. It shows the page number stored in the file, which is the same on every
page, so the frontend counts the pages that have a running header and writes the numbers itself.

`docx-preview` starts a new page only at a break recorded in the file, and lets a page grow when its text
is too long. `python-docx` does not lay out pages, so it records no break where text overflows. The
frontend therefore measures the lines and splits the pages itself. Like Word, it leaves no single line of
a paragraph alone on a page and keeps a heading with the text below it. Before that it corrects the line
spacing, because `docx-preview` counts a multiple from the type size and Word from the font's own line
height, and because it makes room for the default font on every line. Exact pages would need a layout
engine such as LibreOffice wherever the backend runs.

### Storage

Templates, contact details and the last-used templates live in the account database, in tables that
cascade when the account is deleted. Template settings are stored as one JSON value, validated on both
read and write, with defaults filled in for settings added later. The last-used template is stored per
account and document. It is recorded when a file is saved, by a request of its own, because a file saved
from the preview is not built again. Deleting the document or the template removes the record.

The header name is stored on the document beside `author`, both in the graph and in the document's
metadata file.

### API

| Request | Purpose |
| --- | --- |
| `GET /api/export/templates` | List the account's templates, built-in first; with `document_id`, also the one last used for that document |
| `POST /api/export/templates` | Create one |
| `PUT /api/export/templates/{id}` | Change one |
| `DELETE /api/export/templates/{id}` | Delete one |
| `GET` and `PUT /api/export/contact` | Read and change contact details |
| `POST /api/documents/{id}/export/headings` | The heading each chapter gets with a template |
| `POST /api/documents/{id}/export` | Build the file; the response is the file |
| `PUT /api/documents/{id}/export/last-template` | Record the template a saved file was made with |
| `POST /api/documents/{id}/export/template-preview` | Build one tab of a template preview; the response is a `.docx` file |

An export request names a template, a format, and either the whole document or a list of chapter ids.
Another account's document or template reads as not found. An empty list, a `Character` chapter or a
chapter from another document is refused with 422. A duplicate template name is refused with 409,
and changing or deleting the built-in template with 403. A chapter that cannot be read and a document with
no chapter to export are refused with 422.

A template preview request holds the template settings themselves, and either the title page or one
chapter id. It saves nothing, and its settings and chapter are checked by the same rules as a saved
template and an export.
