# Response area and response syntax

## Executive Summary

This module renders prompts and answers in the response strip, the line of text and buttons
between the message log and the chat box. Every flow uses the same strip and the same registry of
named editor functions, so a button only ever passes plain data to a function the editor
registered:
- the model's structured reply to a chat prompt, whose buttons open a chapter and highlight its
  sentences;
- the menu over selected text, which changes inline formatting and, for a whole paragraph, its
  quote layout, and for a quote opens the speaker dialog;
- the corrections offered for a proofreading squiggle;
- the point-of-view problems of a sentence or paragraph, with buttons to ignore those of a sentence or stop ignoring
  them, and to read examples of a fix;
- the unsaved-changes notice;
- a note naming who speaks the quote at the caret, with a button that opens the speaker dialog;
- what the marks on the text under the pointer or at the caret say;
- the prompt commands a word typed after `/` in the chat box could complete to.

Menus are keyboard-navigable, and every new editor menu belongs in the strip rather than in a
floating popover. The speaker dialog is the one modal, because it takes a typed name. Text from
the model or the manuscript never enters the page as markup. When the server attaches its
manuscript tools to a chat turn, it constrains the model to the response syntax; a reply in any
other shape falls back to the message log.

## The panel strip

The message panel stacks the message log, the response area, and the chat box. When a prompt is
submitted (`main.ts` → `AppLayout.beginResponse`), the chat box collapses and the strip shows a
one-line busy spinner — the Lucide `loader-circle` icon from `spinner.ts`'s `createSpinner()`,
animated by the shared `spinning-loader` CSS — until the reply arrives. Any other part of the
renderer can reuse `createSpinner()` for its own busy state. Reply buttons carry the shared
`btn btn--secondary` classes so they share the rounded, coloured button styling in `styles.css`.
Charging a reply (`AppLayout.showResponse`) sizes the strip to the response — larger than the
panel and the strip scrolls instead — and the chat box comes back beneath it, empty and focused
for the next prompt. A failed prompt
(`AppLayout.cancelResponse`) drops the strip and restores the chat box; the failure is reported
into the message log as any other error. The strip also carries the editor's own unsaved-changes
notice — a line naming the open chapter's edit count and a **Save chapter** button — shown when
the writer passes the threshold (see `save-chapter`, below); unlike a menu it never takes focus.

## Response syntax

The model's reply is JSON of one of two shapes — a bare array, or an object carrying `"response"`:

```json
{
  "response": [
    { "text": "Hello world!" },
    { "button": { "label": "Highlight sentence", "function": "highlight",
                  "args": { "chapter_id": "...", "paragraph_id": "...", "sentence_id": "..." } } }
  ]
}
```

- `"text"` — a string, displayed as its own line, which may wrap.
- `"button"` — a control with `label` (the caption), `function` (a *name* looked up in the
  registry of available functions) and `args` (an optional JSON value passed to it as data).

`parseResponseReply` accepts a reply only when it parses to that shape: every array member must
be an object carrying a `text` string or a `button` object with string `label` and string
`function`. Anything else parses as null and `main.ts` falls back to appending the raw reply to
the message log and restoring the chat box (`cancelResponse`), so the spinner does not linger
after a plain-prose answer. A button naming no registry function renders disabled.

When the server attaches its MCP tool to a chat turn, it constrains the reply with the Responses
API's strict structured outputs to the object form above, so a plain answer arrives as a single
`text` item. The bare-array form is still accepted because a reply without MCP is unconstrained,
and a refusal or malformed reply still falls back to plain text.

## The function registry

`AppLayoutOptions.responseFunctions` maps the names a reply may name to functions that receive
the button's `args` value. The renderer supplies it; the args are data, so a reply can never run
code. Names and their functions are specified with the functions themselves.

## `save-chapter` — the unsaved-changes notice

While the open chapter has more than ten unsaved edits (`EditPanel` counts every user edit and
resets the count on save, load, or clear), the editor shows a line — `The chapter has <n> unsaved
changes` — followed by a **Save chapter** button, in the response area. The line is
`unsavedChangesObjects(count)` in `responseArea.ts`, and the button names `save-chapter`, which
runs `EditPanel.save()`. It is shown with `AppLayout.showResponse`, so it renders like a reply
without moving focus; saving drops the count to zero, which clears the strip.

## Command completion

`ResponseArea.showCompletions` lists the commands the chat box offers, as lines rather than
buttons, the highlighted one in blue. Unlike a menu it never takes focus, because the writer is
still typing: the chat box handles the arrows, Enter and Escape, and the frontend README
specifies the keys. The list replaces whatever the strip held, and closing it clears the strip.

## Menu keyboard navigation

The selection and squiggle menus share one keyboard model, implemented in
`AppLayout.showMenu`/`closeMenu` and `ResponseArea.showMenu`. When a menu appears, focus moves to
its first button — highlighted, not clicked, exactly as a mouse hover highlights it. The left and
right arrow keys move the highlight between buttons, clamped at each end; Enter activates the
highlighted button; and Escape, or activating any button, closes the menu and returns focus to the
editor, unless the button opens another menu. An AI chat reply is *not* a menu: its buttons neither take focus nor react to the arrow
keys, so the writer can keep typing in the chat box.

## `highlight` — the registry's first function

`highlight` — its args are `{ "chapter_id": "...", "paragraph_id": "...",
"sentence_indices": [0, ...] }`; the chapter and paragraph ids are required, and
`sentence_indices` hold the 0-based positions of the tool-marked sentences
within the paragraph (an empty or missing list shows the whole paragraph). It
opens the named chapter in the editor when it isn't open already (saving the
dirty open buffer first, exactly a chapter-row click would), scrolls the
paragraph into view, and selects the named sentences as one span as if the
mouse had dragged over them. No second chapter read ever happens: the positions
come from the search tool's marks. While the model is busy the message panel
grows just enough to show the submitted prompt's lines and the spinner; when
the reply arrives it grows to fit the whole reply, capped at half the window
with the strip scrolling beyond that. A button missing either required id, or a
raw-mode editor (the canonical file text, where sentences don't exist as
selections) reports why it did nothing in the message log instead of silently
staying put.

## `quote` — whole-paragraph quote actions in the strip

The selected-text menu adds **Quote para "reading"** and **Quote para "writing"** — filtered to the
one that would actually change the paragraph — only when the selection covers a whole paragraph (or
all but one character of it). Each button's args carry the target `layout` as `{ kind, variant }`,
so a quoted paragraph is always `kind: "quoted"` with a `reading`/`writing` variant and the normal
layout is `{ kind: "normal", variant: "" }`. Because the button click happens later, `quote`
identifies the paragraphs by their canonical ids (falling back to their document-order index when
an unsaved paragraph has no id yet, so merely opening the menu never dirties the buffer) rather
than by document positions that an intervening edit would shift. Choosing a button applies the
layout in one transaction and closes the menu; changing the selection or loading another chapter
while a menu is open closes it as well, while an AI reply in the strip stays open across chapter
loads and highlights.

## `format` — selected-text formatting in the strip

Opening the menu over selected WYSIWYG text (right-click, or Enter with a selection) asks
`What do you want to do with this text: "…"` with a 40-character snippet, then offers the formatting
buttons — **Italic**, **Bold**, **Underline**, **Monospace**, **Normal font**, **Large**, **Small**,
**Normal size**, and **Clear formatting** — and, when the selection is a whole paragraph, the two
quote buttons (above), and for text in double quotes **Dialogue** (below). Each formatting button's args are `{ changes }`, a partial `FormatAttrs`
object (`style`, `weight`, `family`, `size`, `decoration`). The editor merges those changes into the selection's
existing format and applies one `format` mark in one transaction; **Normal font** clears the
`style`/`weight`/`family`/`decoration` overrides (leaving the size), **Normal size** sets `size` to `1em`, and
**Clear formatting** resets everything. `applyFormat` re-checks every value before touching the
buffer, because the args come from the response strip as plain data, and refuses sizes that are not
a positive `em` value.

## `proofreading-replace` / `proofreading-fix-pair` / `proofreading-add-word` — a squiggle's corrections in the strip

Right-clicking a proofreading squiggle — a WYSIWYG severity squiggle or a raw lint marker — reuses
the strip a third way: a first line names the word and its message, then at most five replacement
buttons, a **Fix “ … ”** button when the diagnostic carries a quote pair, and **Add to dictionary**.
In the WYSIWYG view a right-click with text selected opens the selected-text menu instead, even on a
squiggle, so that foreign words can be formatted.
Pressing Enter with the caret inside a squiggle opens the same menu (WYSIWYG only; the raw lint
menu is right-click only). `ProofreadingController` keeps the open diagnostic, so the buttons carry
only the chosen replacement, the pair, or the word itself. Applying a replacement edits the buffer
in one transaction and re-checks the paragraph; a pair fix rewrites the flagged quote and its
partner to matching curly quotes in one transaction and re-checks; adding a word posts it to *this
document's* glossary (`POST /api/documents/{id}/glossary`) and re-checks, and a glossary failure is
reported to the message log while the strip stays open for another try. Changing the selection,
loading another chapter, submitting a new AI prompt, or pressing Escape closes the menu, the last
returning focus to the editor.

## Hover notes — the marked text under the pointer

`AppLayout.showHoverNote` covers the strip with a line for each mark under the pointer and
`clearHoverNote` uncovers it, so a reply or a caret note comes back with its buttons once the pointer
leaves the marked text. It carries no button, because the pointer could never reach one without
leaving that text. It does nothing while the
strip holds a menu, the spinner or the command list, because the writer is using those. Anything shown
while the note is up replaces it for good.

## Caret notes — the marked text at the caret

While the WYSIWYG caret is in marked text, or just before or after it, the strip has a line for each
mark there. Selected text gets none, so the sentences a reply's button highlights leave the reply in
view. In an empty strip the lines come under the speaker of the quote (next section). A reply or a
notice is covered by them, as by a hover note, and comes back once the caret leaves the marked text,
because a reply stays until the next prompt and would otherwise keep every explanation away. A menu,
the spinner and the command list are not covered. A reply that arrives while the caret is in marked text is
shown, until the caret next moves. A hover note is drawn over a caret note.

The lines are worked out again whenever the marks are drawn, so text marked while the caret is already
in it is explained at once, unless the strip holds something else.

## `speaker` — the speaker of the quote at the caret

The utterances and their speakers are specified in `src/dockb/services/README_utterances.md`.

The chapter file wraps each quote in a derived `<span speaker="Title" utterance="ID">`: the chosen
speaker's title, empty when the speaker is unresolved, and the quote's utterance id, shared by
every span of a quote that runs over several lines. The editor reads it as a mark, the way it reads
`<span character="Title">`, and drops it on save. The mark moves with the text as the writer types, so the editor needs no offsets and no
request to know who speaks the quote at the caret.

When the WYSIWYG caret is inside a speaker mark, the strip shows the speaker and one button:

```
Spoken by Mary
[Change speaker]
```

- The strip is driven by the caret only; a click places the caret, so the mouse reaches it too.
  It is not driven by hover, because its button would move away as the pointer reaches for it.
- The line is shown with `AppLayout.showCaretNote`, which shows it only while the strip is empty
  or already holds a caret note, so it never replaces an open menu, an AI reply, or the
  unsaved-changes notice. Like the unsaved-changes notice it never takes focus. It is cleared,
  through `AppLayout.clearCaretNote`, when the caret leaves the quote; that clears nothing the
  caret note did not put there.
- The caret is in a quote when the text just before or just after it carries a speaker mark.
- A mark with an empty speaker shows `Speaker unknown` and the same button.
- A quote without a speaker mark, such as one typed since the last save, shows no line, because
  the editor does not find quotes itself. Its mark arrives with the reply to the next save.
- Something else shown in the strip, such as a menu, a reply or the unsaved-changes notice, takes
  the line's place. The line returns when the writer next clicks in the quote, or moves the caret
  within it, once the strip is free. A save also clears the line, until the marks on the text are next drawn.

**Change speaker** carries args `{ utterance_id }`, the mark's `utterance`, which identifies the
quote however the document has shifted since.

### The speaker dialog

**Change speaker** first fetches the quote's full record,
`GET /api/utterances/{utterance_id}`, then opens a modal dialog:

```
Speaker of "Why?"

Spoken by John — chosen by model and pronoun "he"
Replaces your correction: Mary — John answers Mary's order

Character: [John            ]
          [Cancel] [Use automatic] [Not dialogue] [Unknown] [Apply]
```

- The dialog lists the chosen speaker with the method that chose it, or `Unknown speaker` when
  the chosen verdict is `unresolved`, and, when present, the
  dispute and its reason, the correction the model superseded and its reason, and the other
  verdicts, each with its method only; no confidence is shown. A `manual` verdict is shown as
  `author`. Other verdicts naming the chosen speaker join its line instead of the other verdicts
  (`Spoken by Tobi — chosen by author and model`). An `unresolved` verdict names
  nobody, so it is left out of the other verdicts, and a quote with no other verdicts left shows
  no **Other verdicts** line.
- A choice made in the dialog and not yet saved stands in place of the record's speaker when the
  dialog is opened again, because the server does not know of it. A choice is unsaved while the
  ordinal's `data-speakers` entry differs between the buffer and the last saved chapter. The dialog
  then shows only the choice, worded as in the caret note, without the record's verdicts. The
  **Character** box holds the chosen title, and is empty after **Not dialogue**,
  **Unknown** or **Use automatic**. Each of those three buttons is left out when it is the unsaved
  choice.
- The **Character** box starts with the chosen speaker's title. Enter, or **Apply**, matches the
  typed name through `GET /api/documents/{id}/characters/match` (`ApiClient.matchCharacter`),
  which matches a name the way a POV name matches, against every character's name parts. A match
  is applied under the character's title. No match opens the dialog again with the typed name
  and `No character matches "<name>"`, as the POV flow asks again. A matched title containing a
  comma cannot be stored, because the comma separates entries, so it opens the dialog again with
  `A title containing a comma cannot be a speaker correction`.
- **Apply** sets the record's `ordinal`'s entry in the `data-speakers` attribute of the record's
  `paragraph_id` to the matched title and the record's `text_hash`, in one transaction, exactly as `quote` sets the layout
  attributes, and the next save carries it. Keeping the model's speaker over a superseded
  correction is **Apply** with the box unchanged; restoring the correction is typing its name.
- **Use automatic**, shown only when the quote has a `manual` verdict, superseded or not,
  removes that ordinal's entry instead.
- **Not dialogue** is for quoted text that nobody says, such as a sign. It sets the ordinal's entry
  with the title `-`. The dialog of such a quote reads `Not dialogue — chosen by author` and does
  not offer the button again. Its mark has an empty speaker, so its caret note is
  `Speaker unknown`.
- **Unknown** is for speech that the writer gives to no character. It sets the ordinal's entry with
  the title `?`, so no pass names a speaker for the quote. The dialog of such a quote reads
  `Unknown speaker — chosen by author` and does not offer the button again. A quote whose automatic
  speaker is unknown still offers it, because a later pass could name somebody.
- The quote's mark keeps naming its old speaker until the chapter is saved, so
  after **Apply** the caret note reads `Spoken by <title> — correction saved with the chapter`,
  after **Not dialogue** `Not dialogue — correction saved with the chapter`, after **Unknown**
  `Unknown speaker — correction saved with the chapter`, and after
  **Use automatic** `Automatic speaker after the chapter is saved`, each with the
  **Change speaker** button. The note reads so whenever the caret is in the quote, until the chapter
  is saved or the choice is undone. An undo shows when the caret next moves or the writer clicks.
  A quote without a speaker mark shows its note only until the caret moves.
- The editor's text of the quote is the text of every span carrying its `utterance`, in document
  order, joined by spaces. When it differs from the record's `text` in anything but whitespace,
  the quote has unsaved edits. Whitespace is ignored because the editor and the server place the
  space between a quote's sentences differently. The dialog then shows its information,
  says `Save the chapter before changing this speaker`, and offers only **Close**, because a
  correction must carry the hash of the words it was made on.
- A failed request reports to the message log and opens no dialog.

### `dialog-attribution` — the speaker of a selected quote

The selected-text menu adds **Dialogue** when the selected text starts and ends with a double quote
character of any kind, ignoring whitespace around them. It opens the speaker dialog for that quote
whether or not the quote has a speaker mark. Its args are `{ paragraph_id, text, preceding_text }`:
the first selected paragraph, the selected text, and that paragraph's text before the selection.

- The quote is found among the paragraph's saved quotes,
  `GET /api/utterances?paragraph_id=…`, by its words, ignoring whitespace and double quote
  characters. When the paragraph has several quotes with the same words, the number of them in
  `preceding_text` says which one is selected.
- When none matches, the message log asks the writer to select one whole quote and to save the
  chapter if the quote has changed, because a correction must carry the hash of saved words.

The dialog is a modal rather than a strip menu because it takes typed input, as the POV dialog
does; the strip remains the place for choices made by button alone.

**Any editor menu belongs in the response area.** The strip is the renderer's one surface
for asking "what do you want to do with this?" — one styling, one teardown rule, one place the
writer has already learned — so a new menu reuses it instead of spawning a floating popover with
its own dismissal handling.

## Security

The reply arrives from the model, i.e. from outside the editor. It never enters the DOM as
markup: labels, text and arg values are set through `textContent`/property assignment only, and
no `eval`, template injection or dynamic HTML touches the response path.
