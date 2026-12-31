# Markdown Editor UI Design

## Executive Summary

This document specifies the DockB writing window: menubar, chapter list, editor, message panel,
right-hand reference shelf, and the dialogs behind each command. It records why each interaction
behaves as it does, including chapter open/save, rename/move/renumber/POV, what the chapter list
shows after each title, how it is filtered by a character's POV, mentions or speech, or by where their voice wavers, the bar above the text
with its tabs for raw Markdown, WYSIWYG and a preview of the exported chapter, proofreading corrections, the purple marks under gerunds and point-of-view problems, AI chat, sign-in/recovery/two-factor flows, and the
settings for the AI work done overnight on saved chapters: which of it each document wants, none by default, and
when it may start, 22:00 in the writer's time zone by default. An administrator's menu also leads to the token usage
page, which is a page of its own.

The browser is a thin API client; Electron adds a confined local Markdown cache for writing when the
backend is unreachable. The backend remains the writer of record and of git, so the save icon still
means "unsaved on the backend". Read it for writer-visible behavior; file design is in
`README_markdown_redesign.md`, and account rules are in `README_auth.md`.

## 1. Context and constraints

- **Thin client plus local cache.** The editor talks to the API; the backend is the writer of record
  and the only writer of git (`README_markdown_redesign.md` §3). Electron may also keep a confined
  local markdown cache chosen by the writer; the browser build does not.
- **Platform.** Electron + TypeScript on PC (Linux/macOS/Windows) — the decided front-end platform
  (`README_markdown_redesign.md` §8). Mobile is out of scope; a future Flutter client would drive
  the same backend.
- **Existing API.** Editor operations map onto the document and chapter lifecycle
  endpoints; the document-edit dialog also reads the fixed perspective choices:
  - edit → `GET /api/chapters/{id}/document`
  - save → `PUT /api/chapters/{id}/document`
  - rename → `PUT /api/chapters/{id}` (title)
  - move → `POST /api/chapters/{id}/reorder` with `{after_chapter_id}` (`null` = first)
  - delete → `DELETE /api/chapters/{id}`
  - open document → `GET /api/documents/{id}`
  - edit document → `PUT /api/documents/{id}` (title, author, narrative perspective)
  - document attrs (Settings → Document) → `GET /api/documents/{id}/attrs` (attrs only, no hierarchy load)
  - perspective choices → `GET /api/documents/narrative-perspectives`
  - delete document → `DELETE /api/documents/{id}`
  The document-level renames and deletes additionally move or remove the document's
  owned store files (title-keyed directory and chapter markdown files). The Electron cache mirrors
  those changes after the backend accepts them; the browser client has no cache to mirror
  (`README_markdown_redesign.md`, store README).
- **Editing state.** WYSIWYG and Raw MD are two views of the same canonical document; toggling Mode
  changes rendering, not the model behind the editor.

## 2. Window layout (decided)

```
┌───────────────────────────────────────────────────────────────────────────────┐
│  File ▾                                              ⚙ ▾   [ –   ☐   ✕ ]    │
├──────────────────────┬──────────────────────────────────────────────┬────────┤
│ 📚 document ▾        │ [M↓][Aa][Preview] Title, from …   … n words. │ ║      │
│   ▸ Act I ▾          │           E D I T   P A N E L                 │ ║ right│
│     · Chapter 1      │    WYSIWYG shown; the [M↓] tab shows Raw MD  │ ║ 3px  │
│     · Chapter 2      │                                              │ ║ 10px │
│   ▾ Act II           │                                              │ ║ floor│
│     · Chapter 3      │              <same canonical doc>            │ ║ │││ ▓ │
│ ▕││▌◂ 7×13 grip      │                                              │ ║      │
│ ▕││││││▔ 3px seam    │                                              │ ║      │
│     · Chapter 4      │                                              │ ║      │
├──────────────────────┴──────────────────────────────────────────────┴────────┤
│ ▲ 3px seam, 13×7 grip ▹  ▔▔▔▔▔▔                                             │
│   one line of message… (drag up ⇧ grows scrollback console)                 │
└──────────────────────────────────────────────────────────────────────────────┘
```

Regions:

1. **Top menu bar** (in-window, full width): File on the left; on the
   right, a save icon (shown only while the chapter has unsaved changes), the Settings cog (which
   holds **File Cache**), a blue globe/red unplug connectivity button in Electron immediately left
   of the username, and the signed-in username at the right edge.
2. **Left panel**: document and chapter selector, resizable.
3. **Edit panel**: the bulk of the window; the chapter bar (§5), then the WYSIWYG or Raw MD source of the
   current chapter.
4. **Message panel**: one line by default, growable upward into a scrollback console.
5. **Far-right panel**: ten pixels wide by default, resizable open; placeholder for later features.

Regions 2–4 are separated by resize seams (below); the right panel stays on its own seam, kept at a
ten-pixel floor so the divider never vanishes.

### Resize handles (decided)

All seams use one parametric `ResizeHandle` component, orientation-parameterised:

- **Vertical seam** (left panel ↔ edit; edit ↔ right panel): a thin vertical line with a
  six-dot grip icon at its centre. Dragging resizes both neighbours (one wider, the other
  narrower); cursor `ew-resize`.
- **Horizontal seam** (edit ⇕ message panel): the same component rotated 90°; cursor `ns-resize`.

A seam rests slightly whiter than the panels it divides and turns green only while it is dragged.
The grip shows its outline on hover or keyboard focus. Every panel enforces a minimum size so no divider becomes impossible to grab:
`AppLayout` clamps each panel to at least 10px (the left chapter list stays at 120px minimum and the
message console at 24px minimum height), and the right panel starts at its 10px floor.

## 3. Menus (decided)

- **File ▾** — **Open** (the select-document modal, §8), **Import…** (pick a document directory
  and send it to `POST /api/import`), **New chapter** and **New character** (add one at the end
  of its own list; see "New chapter and New character" in §4), **Info** (the document's word count),
  **Word frequency…** (below; disabled offline), and **Delete ▸ Document** (delete a whole document:
  pick it, confirm, then `DELETE /api/documents/{id}`; if it was the open document the
  editor and chapter list clear). Sign out and the user's settings live in the username's own
  menu (§3.1); there is no in-app quit button.
- **Settings ⚙▾** — a cog glyph instead of the word "Settings". **Document…** edits the
  currently open document's title, author, and narrative perspective; with no document
  open it says to open one first. **Language…** opens
  a dialog listing the proofreading languages the backend checker supports (`GET
  /api/check/languages`; the dialog falls back to its built-in list if that request fails),
  scrollable, current one marked, Cancel/Apply; choosing one sets the language used for backend
  spelling and grammar checks and the WYSIWYG editable's `lang` attribute, and saves it per account
   with `PUT /api/check/language` so the next startup restores it. **Dictionary…** opens
   the document's glossary. **Chapter list…** opens a dialog with three checkboxes, **POV**,
   **Word count** and **Percentage**, choosing what follows each chapter title (§4); the choice is saved per account
   in app state, and before the first choice only POV is shown. **File Cache…** (Electron only) chooses the local markdown mirror (§10).
   The browser's own spellchecker is turned off, so the `lang` attribute no longer selects a native
   dictionary.

The menu bar is drawn in-window (HTML), not the native Electron menu, so its styling is ours and
stays identical across platforms; the native menu is removed at startup
(`Menu.setApplicationMenu(null)`), so the in-window bar is the only one.

### 3.1 The username menu (decided)

The signed-in username sits at the right edge of the menubar as a button — a `user-round` icon and
the name. Clicking it shows **Sign out** and **Settings** in the response area and moves focus
there; Escape closes the menu and returns focus to the editor, matching the other response-area
menus. **Sign out** is the old File → Sign out: offer to save an unsaved buffer, end the session
with `POST /api/auth/logout`, clear what the session owned, and show the gate again. **Settings**
opens the user settings modal (§8). Its **"Enable raw markdown mode"** checkbox is off by default; once ticked it
turns the chapter bar's raw tab on, and the choice is stored per user, so it holds in later sessions too.

An administrator's menu also has **Admin**, which offers to save an unsaved buffer and then opens the token usage page
([`README_token_usage.md`](README_token_usage.md) §5) in the same window. It is disabled offline, because the page
comes from the server.

## 4. Left panel: document and chapter selector (decided)

- Lists documents; each shows its chapters grouped under **act headers** (collapsible), with
  `Character` chapters in a **Characters** section after the acts. Group membership comes from
  each chapter's `act` and `category`: a chapter moved into a run of same-category chapters
  belonging to a different act adopts that act. A move cannot cross categories — the drop bar
  appears only inside the mover's category, and the server rejects a cross-category landing.
  Beyond the current document, other documents appear here too — place descriptions, world
  building, supporting research — to be defined later.
- Width is user-resizable via the vertical seam.
- Right-clicking a chapter opens the context menu: **Edit, Read-only view, Rename,
  Chapter attributes, New chapter, Move, Renumber, POV, Delete** for a manuscript chapter; a
  character chapter offers **New character** and **Analyse voice** in place of **New chapter** and drops **Move**, **Renumber**, and **POV** (they
  are not a manuscript's to move or number, and a character has no point of view). **POV** opens
  a name modal: the typed name is matched case-insensitively against the document's characters —
  each nickname, then the first name, then the surname, then the full first-plus-middle-plus-surname
  name, with hyphens treated as word separators — and a near miss suggests a character
  (replacing the typed text, warning shown, the modal staying open). An empty name clears.
  (A metadata YAML entry is a later addition once per-chapter `*.yaml` meta files exist.)
- **Edit** — opens the chapter (`GET /api/chapters/{id}/document`) in the edit panel. Clicking the
  chapter already shown in the panel saves and reads nothing: the buffer stays as the writer
  left it, dirty or clean.
- **Rename** — a modal with a single field for the new name and **Cancel / Rename**.
- **Delete** — a confirmation modal first: **Cancel / Delete**.
- **Move** — enter move mode: a **solid bar** is drawn under the chapter name nearest the mouse.
  Moving to the bottom/top of the list scrolls it; the further above top (or below bottom) the mouse
  goes, the faster it scrolls, and the bar reappears under the newly revealed chapters. Clicking
  commits the move at that position (reorder via `after_chapter_id`); the chapter it lands next to
  determines the act it adopts (decided server-side) when that chapter is the same category.
  The bar is hidden, and a click does not commit, when the pointer is over the other category.
  **Esc** or a **click outside the list** cancels move mode.
- The chapter shown in the edit panel stays selected in the list: a reload after **Rename**,
  **Move**, **Renumber**, or **POV** keeps the selected row, while loading another document — or
  deleting the chapter — leaves nothing selected.
- After each title, in parentheses and in amber, come the values chosen under **Settings ⚙ →
  Chapter list…**, comma-separated and always POV first, then word count, then percentage:
  `Opening 1 (Jael, 2314, 07%)`. The percentage is the share of the manuscript's words that come
  before the chapter, in list order, rounded down to two digits, so the first chapter shows `00%`
  and none shows `100%`. It counts the whole document even while a filter hides some chapters,
  and a save that changes a chapter's word count updates the percentages after it. A value the
  chapter does not have is left out, and a row with nothing to show has no parentheses; only
  manuscript chapters have a POV or a percentage. A word is a word or number token, or an untyped token holding a
  letter (`O’Donnell`), but not a contraction piece split off the word before it (`n’t`, `’s`).
  A save, whether to the server or to the file cache, updates the chapter's row at once from the
  saved text alone: the POV its front matter names, and the word count the editor's header shows.
  That count splits the text at spaces, so it can differ a little from the server's, which returns
  when the list is next fetched. A filter in place keeps the chapters it lists until it is applied again.
  The message log then shows the sum of the list's word counts, Character chapters left out: `The
  document contains 81,204 words.` Uploading several cached chapters logs it once.
  The selected row draws its title and number in green on a pastel-blue background.
- A **filter bar** spans the top of the column and stays in view as the list scrolls: a pulldown
  (blank, **POV**, **Mentions**, **Spoken**, **Voice**, **Word**), a character name box (the words to find, for
  **Word**), and a list-filter icon button with the
  tooltip "Filter chapters" (Enter does the same). The name is matched exactly as the POV modal
  matches, accents ignored ("jon" finds "Jón"), but a near miss suggests nothing.
  A match shows the character's title in the box and lists only the manuscript chapters whose POV
  is that character, whose mentions name it, or where it is the chosen speaker of at least one
  quote; acts left empty and the Characters section are
  hidden. A blank pulldown, or a name that matches nobody, blanks both fields and lists every
  chapter. The filter survives a reload of the same document; opening another document clears it,
  and so does starting a **Move**, whose drop bar needs every chapter in view. Filtering needs the
  server, so offline it reports "Unavailable offline." Mentions come from each chapter's mentions
  rollup, so a chapter whose mentions have not been evaluated yet matches nothing; speakers come
  from the attribution passes, so a quote they have not attributed yet speaks for nobody. Applying
  the filter fetches the chapter list again, because those passes update both in the background
  after a save; a filter left in place shows the rollups as of when it was applied.
  While a Mentions filter is set, the editor gives every paragraph that mentions the character a
  `--accent-light-bright-bronze` background, in whichever chapter it shows; the paragraphs come
  from the chapter's `data-mentions` spans as last loaded. Hovering a character highlights
  that character's names in pale green over the filter's colour. While a Spoken filter is set, the editor gives the same
  background to the words of each quote whose speaker span names the character, not to the
  paragraph around them; the quotes come from the chapter's speaker spans as last loaded, so a
  paragraph a save changed, or a switch to raw and back with unsaved edits, shows no mark until the
  chapter is loaded again after the attribution passes.
  **Voice** lists the manuscript chapters with a line that does not sound like the named character, or like
  whoever speaks it when the name is blank, and gives those lines the same background. Pointing at one shows how it
  differs. The response area says how many lines were found, that a character's voice has not been analysed, in which
  case no chapter is listed, or that it was last analysed a week or more ago and how many lines have changed since.
  [`README_voice.md`](src/dockb/services/README_voice.md) specifies which lines waver.
  **Word** lists the manuscript chapters with a paragraph containing the typed words, by the rule
  in `README_API.md` under **Word Match** (each word a case-insensitive word start, in order, any
  whitespace between); the box keeps the words as typed, and blank words list every chapter. While
  a Word filter is set, the editor gives the same background to each match in the open chapter,
  run on to the end of its last word, recomputed as the writer types. The name box fills the space the pulldown
  and buttons leave, but never narrower than 40px. An X button at the right end of the bar blanks
  it, lists every chapter and removes the filter's marks from the editor; an answer still on its
  way from the server is then ignored.

### Search in the open chapter (decided)

- A bar under the editor's text, as wide as the editor, holds the label **Search**, a box that shows
  20 characters, and four icon buttons: search, previous match (up), next match (down) and clear (X).
- Ctrl+F puts the focus in the box while a chapter is open and the focus is in the editor, in the
  chapter column, or nowhere, which is where a click on a chapter row leaves it. Anywhere else, and
  while a dialog is open, the browser keeps the key.
- The search button, or Enter in the box, searches the open chapter by the Word filter's rule. Every
  match gets the filter's amber background, the caret goes to the start of the first match, which is
  scrolled into view, and the focus returns to the editor. With no match the focus stays in the box and a red "Not found."
  follows the buttons. The search button is disabled while the box is blank.
- A single word that is, ignoring case, a character's title, first name, surname or nickname searches
  for that character instead (every character it names, when several share it). It marks the text the
  server marked as naming them, `<span character="Title">`, and every occurrence of any of their names
  as a whole word, so a name typed since the chapter's last mention pass is found too. Names are
  matched whole because a short name such as "Jay" would otherwise mark "Jaybird". The names come from
  the chapter list the editor already holds, so the search makes no request. In the raw view, text
  inside a tag is never marked, so the titles in `character` and `data-mentions` attributes are not
  found.
- X empties the box, removes the search's marks and disables the other three buttons, leaving the
  focus in the box. Enter in a blank box clears the marks too.
- Up and down go to the nearest match before and after the caret, and each is disabled when there is
  none. A caret inside a match counts as on it; a caret just after its last letter has passed it. A
  first or last match that the caret is in, but that has been scrolled out of sight, can be returned
  to with the button that would otherwise be disabled.
- The search belongs to the open chapter: it survives a save and a switch between the views, and
  opening another chapter clears it. Its marks are separate from the Word filter's. The raw view
  searches the file's markup too, since that is the text it shows.

### Word frequency (decided)

- **File → Word frequency…** opens a dialog of what the open document uses most, with the tabs
  **Names**, **Characters**, **1 word**, **2 words** to **5 words**, and
  **Close together**, the words used again within three paragraphs. What is counted, and whose each name is, is
  specified in [README_word_frequency.md](src/dockb/services/README_word_frequency.md). A name used
  in several forms shows its total above them.
- Clicking an entry hides the dialog and sets the chapter list's Word filter to it. That filter also
  finds longer words, so "look" lists and highlights "looked" too.
- **Characters** has a row for every character sheet: the number of manuscript paragraphs the
  character is in, the number that mention them, and the number they speak in. Clicking the name or
  the mentioned count hides the dialog and sets the Mentions filter to that character, and clicking
  the speaks count sets the Spoken filter. A count of zero cannot be clicked. The filter is set by the
  character's id, because a title can also be another character's nickname.
- The dialog is hidden, not discarded, by a click on an entry or by **Close**. A list icon in the
  menubar, shown while there is a report, brings it back with the same tab and scroll position and
  without counting again, even offline.
- **Count again** in the dialog, and the menu item, count the saved text anew. A failed recount
  keeps the last report. Opening another document, or signing out, drops the report.

### New chapter and New character (decided)

- From the context menu the new chapter goes after the right-clicked row; from the File menu it
  goes after the last manuscript chapter (first, when there is none), and a new character after
  the last character (after the last manuscript chapter, when there is none). Both are disabled
  offline.
- **New chapter** asks for a title. **New character** asks for first name, surname, age (a whole
  number), location, and gender (blank, male, or female); its title is the first name and
  surname joined by a space, so at least one of them is required. The id is a fresh UUID and the
  category follows from the entry chosen; the server sets the act (`README_API.md`, POST Chapter
  Data).
- Once created, the list reloads with the new row selected and the chapter opens in the editor.
  A new character's buffer gains six paragraphs — Role in Story:, Physical Description:,
  Personality:, Occupation:, Habits/Mannerisms:, Background: — which stay unsaved until the
  writer saves; its names, age, location and gender are saved at creation.

### Attributes (decided)

- **Chapter attributes** in the chapter list's context menu opens a form for the right-clicked chapter, open in
  the editor or not: **Character attributes** for a character chapter, **Attributes** for a manuscript
  chapter. The entry is disabled offline.
- **Character attributes** asks for first name, middle names, surname, nicknames (both lists
  separated by commas), age, location, and gender. It never renames the chapter.
- **Attributes** asks for the title and the POV character, whose name is matched as the chapter
  list's **POV** does. A blank or used title changes nothing; an unknown POV is refused before
  the title is changed.
- **OK** stores the attributes at once. If the chapter is open, unsaved text stays in the editor, unsaved, and the
  identity line shows the new values. A refused value keeps the form open with a warning.
- Unsaved front matter of the same chapter must be saved before either form opens, because the form starts from the
  stored values and would drop what was typed.

## 5. Edit panel (decided)

The central panel, taking up most of the window. It renders the current chapter's canonical text in
the selected Mode (WYSIWYG | Raw MD) and is where the interactive syntax checking from
`README_markdown_redesign.md` §7 is displayed: remark-lint structure diagnostics and backend
LanguageTool diagnostics, anchored to the sentence text as displayed, in both views, never part of
a save.

The panel is a sheet of paper, bordered and inset in a narrow very light ochre margin. In WYSIWYG
mode it has a shadow, an uneven grey line outside its border, a faint halftone picture behind the text and a
subtle shade from white at the top left to grey at the bottom right; in Raw MD it is plain white. Raw
markdown is Courier Prime, falling back to the system monospace face when the web font is
unavailable; WYSIWYG text is in the font chosen in the user settings (§8), which also set
the text size of both.

### Chapter bar (decided)

A bar one line high sits above the text and does not scroll with it. It shows in every mode, on
`--accent-very-light-ochre`. From left to right it holds:

- **Tabs** that choose how the chapter is shown: the markdown icon (an "M" over a down arrow) for Raw
  MD, the Aa icon for WYSIWYG, and **Preview** (below). The selected tab is `--accent-light-bright-ochre`, the others have
  the bar's own colour, and the one under the pointer is `--accent-light-ochre`. Raw markdown is off
  by default, so the raw tab starts disabled with the tooltip "Change user settings to enable raw
  markdown mode."; the user's settings (§8) enable it, and disabling it again drops the editor back to
  WYSIWYG.
- **The template pulldown**, only while Preview is selected. It has no visible label.
- **What the chapter is**: the title in green and, for a manuscript chapter with a point of view, "from
  the point of view of …" in dark ochre; for a character, the parts of the name. Text too long for the
  bar ends in an ellipsis.
- **"This chapter contains n words."** at the right, for a manuscript chapter only. It follows the
  writer's typing.

### Right-click (decided)

A right-click in the edit panel opens the menu for what is under the pointer, or nothing. The browser's own
menu appears only in the search box, where it pastes.

### Preview (decided)

The Preview tab replaces the editor with the open chapter as a Word export would show it, read-only.

- Unsaved edits are saved first, because the server builds the preview from the saved chapter.
- The pulldown starts on the template the document was last exported in. Picking another builds the preview
  again. The pick lasts until the page is reloaded or another document is previewed, and does not change
  the template the export dialog starts with.
- Clicking the tab while it is selected does nothing. The preview is built again when the chapter's attributes
  are saved, or the editor loads the chapter from the server again.
- If the edits cannot be saved, or the preview cannot be built or displayed, the response area says why.
- Opening another chapter, jumping to a place in the text and going offline return to the WYSIWYG editor,
  even when Preview was reached from Raw MD.
- The search bar, the formatting popup and any open editor menu are hidden, and Ctrl-F and the formatting and
  quote commands do nothing, because there is no selection for them to act on.
- The tab is disabled offline, while no chapter is open, and for a Character chapter, which is never exported.
- Preview is never stored as the mode to start in.

Both views edit the **same canonical document**: the text is the model, and toggling Mode changes
rendering, not the document behind the editor. The WYSIWYG is an editing surface, *not* a semantic
editor — the user types and edits prose in it (editing is allowed in either view), but nothing in
it restructures the document or the knowledge graph.

### Remembered position (decided)

- Each chapter reopens where it was left: the same selection (or cursor) and the same part of the
  chapter scrolled into view, in either editor mode. The read-only right panel keeps no position.
- Positions are kept in this browser's `localStorage`, per user, for at most 500 chapters (the
  least recently left go first); deleting a chapter forgets its position.
- A place is named by its paragraph's `data-par-id` and an offset into the paragraph, and the
  scroll by the paragraph at the top of the view and how far it is scrolled past, so text added
  or removed elsewhere in the chapter does not move them. A paragraph with no id yet is named by
  its offset into the whole chapter; a paragraph that is gone falls back to the same fraction of
  the way through the chapter.
- The position is recorded when another chapter is opened, when the chapter is saved, two
  seconds after the cursor or scroll stops moving, when the window closes, and at sign-out.
  Recording it never marks the chapter unsaved.
- On opening, the selection is put back at once and the scroll a frame later, once the text is
  laid out; a jump to a chosen place (a speaker's quote) made meanwhile wins over the scroll.
- The chapter last opened in each document is kept in the same place, so reloading the page, or
  opening the document again, selects that chapter and reopens it where it was left. A chapter
  that has been deleted, or is no longer in the document, opens nothing.

### Editor implementation (decided)

The Raw MD view is CodeMirror 6 (`@codemirror/lang-markdown`). Its long lines wrap to the panel,
for display only: the later rows of a line are indented by two characters and have no line number, because a
line break means something in the file. A tag's attribute, such as `data-speakers="…"`, moves to the next row whole
unless it is wider than a row. The WYSIWYG view is ProseMirror
holding the canonical text as a paragraph-per-line document, with markdown-it heading detection
fed to node decorations — so Mode toggling never serializes text back out and the round trip is
byte-stable by construction. Spelling and grammar are checked by the backend (LanguageTool over
`POST /api/check`), not by the browser: native spellchecking is disabled, and the WYSIWYG
editable's `lang` attribute (the writer's saved language, else `en-US`) is the checker language plus
accessibility metadata, rewritten by the Settings → Language… dialog (§3). Span-aware highlighting of the
inline HTML (`data-par-id`,
`data-triple`, `data-spo`) and remark-lint diagnostics in the edit panel are still planned
(`README_markdown_redesign.md` §7). This supersedes the earlier open option "markdown-it + HTML,
or TipTap": TipTap was rejected because it is a structured-document (serializer-out) editor.

LanguageTool proofreading checks the paragraph holding the cursor, debounced at about 500 ms; the
focused sentence is the cursor's sentence. Diagnostics for other paragraphs are cleared, and a
reply whose paragraph has already changed is discarded. The squiggle shows the diagnostic's
severity. **Right-clicking a squiggle** with no text selected asks in the response strip: a line naming the word and
its message, up to five replacements, and **Add to dictionary**. Choosing a replacement applies
it to the buffer — the writer's next
save is still the only write to the file — and adding a word stores it in *this document's*
glossary (`PUT /api/documents/{id}/glossary`), then re-checks; the word is not added to any
account-wide or LanguageTool dictionary. Right-clicking selected text that is not a diagnostic
keeps the existing quote actions in the same strip (§4).

In **Raw MD** the same rule reads the canonical paragraph holding the cursor: front matter and
the paragraph's span lines are skipped, inline span markup is stripped, HTML entities are
decoded, and each sentence line keeps the newline the writer sees. Diagnostics map back through
those offsets onto CodeMirror lint markers; right-clicking a marker opens the same strip actions,
and a replacement edits the canonical buffer in place.

**Marked text.** In WYSIWYG mode the editor puts a purple squiggle under text that deserves a second
look, throughout the open chapter. While the pointer is over it, a tooltip just above the marked text says
why, in dark purple on a white that the text shows through. When the caret enters the marked text, the
message log says why, and keeps it (`frontend/src/renderer/layout/README_response_area.md`, "Marked
text"). Where marks overlap, each one gets a line. A proofreading
squiggle on the same word is drawn instead of the purple one, and answers a right-click before it,
because it is the one that corrects the text. There are two kinds, and neither ever reaches the file:

- **Gerunds:** an -ing verb used as a noun, as in "before *leaving*", and not "she was running" or "the
  running water". They are worked out from the text on screen, saved or not, about 500 ms after the writer
  pauses. `src/dockb/services/README.md` (Word notes) says how a gerund is told apart.
- **Point-of-view problems:** whole sentences that break the document's narrative perspective. Editing a
  sentence removes its squiggle, and judging a paragraph again replaces the paragraph's squiggles. They
  stay through a save and a visit to Raw MD. The server remembers them, so they are shown again whenever
  the chapter is opened, except on sentences edited since.
  When the document asks for suggestions, a line under each explanation says how to fix it.
  Right-clicking a marked sentence shows the same with an **Ignore in this sentence** button, which
  takes the squiggle away for as long as the sentence's words stay the same.
  `/analyse-pov` lists a paragraph's problems with the same button to ignore them. Ignored
  problems stay in that list, with a **Stop ignoring** button.
  `src/dockb/services/README.md` (Point-of-view analysis) says how they are found.

**Decorations** are ProseMirror's mechanism for rendering over text without changing it. A
decoration applies a CSS class, style, or injected DOM element to a range of the flat document
text, keyed to document positions so it maps automatically as the user types. Three kinds suffice
here:

- **Inline decoration** — a class/style over a range of text (e.g. `em` over `*text*`, or a class
  over a `data-spo` span).
- **Node decoration** — attributes/class on a whole block node (e.g. styling one highlighted
  paragraph).
- **Widget decoration** — an extra DOM element at a position, not part of the text (e.g. a grip, a
  chip).

In Raw Mode the markdown markup is shown (`show-markup`); in WYSIWYG it is hidden (`hide-markup`) or
styled — the two views are the same document with different decorations.

### Paragraph-anchored operations (planned)

Paragraph identity already lives in the text (`data-par-id` spans), so paragraph-anchored oper-
ations reduce to locating an id in the buffer and decorating its range. The first planned example:

- **Find a paragraph by id and highlight it** — the editor finds the paragraph whose `data-par-id`
  matches, scrolls it into view, and highlights it (a decoration over its range, visible in both
  views). Clients include diagnostics jumping to a flagged sentence and the left-panel navigation.

This is one instance of a general paragraph-anchored find/highlight capability, kept cheap by the
text-is-the-model architecture; further instances are anticipated. The same identity mechanism
underlies cursor/view recovery after a save (`README_markdown_redesign.md` §5).

## 6. Message panel (decided)

A strip under the edit panel showing one line by default: the **chat box** alone. Dragging the
horizontal seam makes it taller, revealing a **scrollback console** of earlier messages above the
chat box. Its role is the console: save results (canonicalized, change summary), errors, and
delivered diagnostics — plus the AI chat history: a submitted prompt moves into the log as its
newest line and the model's reply follows it. From the first submit the panel holds a third
strip, the **response area**, between the log and the chat box: a spinner while the prompt is in
flight (the chat box collapses meanwhile), then the reply in the response syntax with its text
lines and buttons. The chat box is always a whole number of text lines high (about one third of
the panel by default, growing automatically as its typed text needs more lines); the console and
the response area scroll when their content outgrows the panel. `frontend/src/renderer/layout/README_response_area.md`
specifies the response syntax.

## 7. Right panel (read-only chapters)

Far right, now the mirror of the chapter list — the same default width, not the
10 px sliver. A tab strip across its top lists chapters shown read-only: the
writer-added ones first (kept until closed), then the characters the paragraph
under the cursor mentions (replaced as the cursor moves). The opened chapter is
the writer's markdown file rendered read-only — shown as-is when it exists,
hydrated from the graph only when it does not. The full spec, including the tab
truncation, the mention map that drives the automatic tabs, and the
response-area function that opens a chapter scrolled to a paragraph, is in
`frontend/src/renderer/layout/README_right_panel.md`.

## 8. Modals (decided)

- **Rename chapter** — name field + **Cancel / Rename**.
- **Delete confirmation** — "Are you sure you want to delete <chapter>?" with **Cancel / Delete**,
  shown before any delete runs.
- **Sign out with changes** — asked before the session ends: "Save chapter first?" with
  **Cancel / Discard / Save**. **Cancel** keeps the
  session and closes the dialog, **Discard** ends the session without saving, **Save** saves first
  and then ends it. A save that fails leaves the dialog's outcome unspent: the session survives and
  the buffer stays dirty, so nothing typed is lost to a failed write.
- **No last document on start** — a list to pick a document from, when app state has none.
- **Open document** (File → Open) — a scrollable list of documents by title, fetched from
  `GET /api/documents`. Clicking a row selects it and enables the **Open** button (disabled
  until a row is chosen); **Open** loads the chosen document, **Cancel** dismisses the modal.
- **Delete document** (File → Delete → Document) — the same scrollable list with **Cancel /
  Delete** (Delete disabled until a row is chosen). Picking a document and pressing **Delete**
  opens a second confirmation, "Are you sure you want to delete <title>?" with **Cancel /
  Delete**; only that second **Delete** calls `DELETE /api/documents/{id}`. If the deleted
  document was the one open in the editor, the editor and the chapter list clear
  (`PUT /api/app/state` forgets it as the last document).
- **Edit document** (Settings → Document) — a modal pre-filled with the open document's
  title, author, narrative perspective, and dialogue quotes; the perspective field is a select containing
  **None** and the codes from `GET /api/documents/narrative-perspectives`. **Dialogue uses** chooses
  double or single quotes; **Save** asks for confirmation when it changed, and declining returns to the
  dialog with its edits. Four checkboxes, all off by default, choose the AI work done on saved chapters every
  night: **Identify characters and speakers with AI in saved chapters every night**; **Analyse the
  point of view of saved chapters every night**, which does nothing while the perspective is **None**;
  **Index the book every night so that the assistant can find passages by meaning**; and
  **Analyse new and changed dialogue every night, for characters whose voice was analysed before**.
  The checkbox under them, **Allow the LLM to reply with
  suggestions**, also off by default, lets every point-of-view analysis, nightly or not, say how to fix
  a sentence at fault. A paragraph analysed before it was ticked gets them once `/analyse-pov` is run on it
  or `/analyse-chapter-pov` on its chapter. The dialog reads only the
  document attrs (`GET /api/documents/{id}/attrs`) so the dialog does not wait on the full
  document. The edited values
  stay in the modal until **Save** (disabled while the title is blank). **Save** sends every
  field via `PUT /api/documents/{id}` — which renames the document's store directory when the
  title changed — then reloads the chapter list; **Cancel** discards the edits, and when no
  document is open it asks the writer to open one first.
- **User settings** (username menu → Settings) — a modal with a checkbox, **"Enable raw markdown
  mode"**, off by default, and a time, **"Run AI work after"**, 22:00 by default. Ticking it and choosing **Done** turns the raw-markdown view on for the
  session (and enables the chapter bar's raw tab); unticking it drops the editor back to WYSIWYG and
  disables the tab. The choice is stored per user as `raw_markdown_enabled` in app state (when
  online), and restored at start-up before the stored edit mode, so a writer who left the editor in
  Raw MD returns to Raw MD.
  A changed time is stored as `after_hours_start`, with the browser's IANA zone as `time_zone`; the
  server holds the AI passes a chapter save causes until that time. At start-up the editor also stores
  the browser's zone when it differs from the stored one, so the time follows a writer who travels.
  **"Editor font"** chooses Courier, Andrea Typed (the default), Victoria, Splendid, Monospace, JMH
  Typewriter, Alte Haas Grotesk, Liberation Sans or Latin Modern Sans for WYSIWYG text; raw
  markdown is always Courier. The choice is stored per user as `editor_font`.
  **"Editor font size"** is a pulldown of typical sizes, 18 pixels by default. A stored size that is
  not a typical one is offered as well, so it survives **Done**. The size applies to the text in both
  modes and is stored as `editor_font_size`.
  **"New documents use"** chooses double (the default) or single quotes for the dialogue of documents
  created or imported later. It is stored as `dialogue_quotes`, and disabled offline.
- **Sign in** — always: `GET /api/auth/config` always reports `login_required: true`, so there
  is no mode in which the gate is skipped. The gate carries a **username / password form**, which
  posts to `POST /api/auth/login/password`, and a **Forgot password?** button. It is password-only:
  there are no provider buttons, so an account that exists only through OAuth has to be given a
  password by an administrator running `dockb users set-password` before it can open the editor.
  The backend's OAuth routes (`GET /api/auth/login?provider=…` and `/callback`) still work and are
  unchanged; only the editor stopped offering them. A first-time user on a temporary password is
  shown a **change your password** screen instead, and the manuscript routes answer 403
   `password_change_required` until they do (`README_auth.md` §7).
- **Forgot password** — asks for the account address, posts it to
  `POST /api/auth/password-reset/request`, and acknowledges with a message that a 24-hour link has
  been emailed. The acknowledgement does not say whether the address belongs to an account.
- **Reset password** — opened by `/editor/?reset-password=<token>`. It asks for the new password
  twice, posts the token and password to `POST /api/auth/password-reset/confirm`, and on success
  tells the writer to sign in. A bad or spent token stays in the dialog as an error.
- **Two-factor challenge** — shown when password sign-in returns a challenge. It explains whether
  the account uses an authenticator or email, posts the code to `POST /api/auth/2fa/verify`, and
  opens the editor only once the code verifies; an error leaves the dialog open with a cleared code.
- **Set up two-factor authentication** — offered after interactive logins on accounts with no
  second factor. It says "It is advisable to add a second factor to protect your account." above
  one row of three buttons: from left to right **Not now** (`--accent-light-bright-red`), **Email code**
  (`--accent-light-bright-stone`) and **Authenticator app** (`--accent-light-bright-azure`). TOTP enrollment shows the secret, provisioning URI, and QR code; email enrollment
  shows a code field and **Resend code**. **Confirm** enables the chosen method only after a valid
  code, while **Not now** skips the offer without blocking the manuscript.
- **File cache** (Settings → File Cache, Electron only) — explains that the cache is not the record:
  "The 'file cache' is the directory where documents will be stored on your PC. This is a cache, not
  the actual storage." and "The documents are stored in a database and with versioning, on the
  remote server." Its one button is **Choose the file cache directory**; on startup with no
  directory it has no Cancel, while the cog version may be cancelled.
- **Cache conflict** — shown when a backend load finds a different cached copy: "The cached copy of
  this chapter differs from the server. Save the cached text to the backend first, or replace it
  with the server version?" with **Overwrite cache / Save to backend**.
- **Go offline / Go back online** — a Yes/Cancel confirmation before either switch. Going offline
  saves pending cache writes and downloads this document; going back online saves pending writes
  and uploads this document. A failed backend fetch in Electron offers the same offline question.

### Unsaved-change detection (decided)

"Local changes" for the sign-out prompt compares the editor text against the last **canonical** text the
backend returned — not against what the user most recently typed — because the canonical round trip
reformats. A save icon in the menubar makes the state visible: it appears exactly while the
chapter has unsaved changes, carries the tooltip "Save the chapter", and saves the current chapter
through `PUT /api/chapters/{id}/document` when clicked.

## 9. Start-up behaviour (decided)

On launch the editor asks `GET /api/auth/config`, which always reports `login_required: true`,
so the **Sign in** gate is always shown; the username comes from `GET /api/auth/me`, which also
reports `password_change_required`, `two_factor_enabled`, and `two_factor_method`, and is shown in
the menubar. A password sign-in can insert the two-factor challenge before a session exists, and the
no-2FA offer follows a completed interactive login. A link to
`/editor/?reset-password=<token>` opens the reset-password modal. Once signed in it restores the **last document**
from app state. If there is one, it loads the chapter list (panel widths and mode live in the
same state). If there is none, it shows the **select a document** modal. In Electron, when no file
cache directory has been chosen, the **File cache** modal appears first. The state is stored
per-user on the backend: `GET/PUT /api/app/state` backed by the SQLite `app_state` table (see
`README_auth.md`). Raw markdown mode is **not** part of that state: it starts off every session,
and is only turned on from the user's settings when the writer asks for it.

Signing out returns here rather than closing anything: **Sign out** (in the username's menu) ends
the session, clears the chapter list, the editor buffer, the save icon and the username in the
menubar, and the next pass begins again at the sign-in gate above. Cancelling that gate stops the
editor instead — with no session left, every request that pass would make is a guaranteed 401.

## 10. File cache and offline mode (decided)

Electron's file cache mirrors the backend's markdown layout under a writer-chosen directory:
`<document title>/<Act X | Act None | Characters>/<chapter title>.md`. Titles are sanitized into
single path segments, a blank act is `Act None`, and character chapters live in `Characters/`. The
directory is remembered in renderer localStorage and the main-process IPC confines every operation
beneath it, rejecting escaping paths and symlinks.

Opening a chapter refreshes its cache file; edits autosave to the cache after five seconds without
clearing the backend-dirty save icon. A chapter with cache edits that differ from the server triggers
the conflict modal above. After a backend structural change, chapter rename, renumber, move and
delete move or remove the cached file (including between act directories), and document rename or
delete moves or removes the cached directory.

A blue globe marks online and a red unplug marks offline. Offline, loads and saves use the cache
only, chapter saves stay dirty, chapter-structure actions and all other backend writes are disabled,
and a missing cached chapter reports "Chapter is not available offline." Returning online flushes
pending cache writes, uploads every backend-dirty chapter of the current document, reloads the
active chapter, and only then flips the icon back online; a failed upload keeps the editor offline.
The browser build has no file-cache or offline UI.

## 11. Resolved questions

The open questions in earlier revisions have been settled:

- **App state** — backend per-user `GET/PUT /api/app/state` over the SQLite `app_state` table
  (`README_auth.md`), not a local Electron `appData` file. A `PUT` changes only the fields its
  body carries; a field sent as `null` is cleared.
- **Acts** — grouping headers only, not model entities; membership comes from each chapter's `act`
  front-matter attribute, adopted server-side when a chapter is moved.
- **Message panel** — the console for save results, errors, delivered diagnostics, and the AI
  chat: prompts move into the rolling log, the model replies below them in the response syntax
  (`frontend/src/renderer/layout/README_response_area.md`).
- **Move-mode cancellation** — Esc or a click outside the list.
- **Menubar** — in-window (HTML), not the native Electron menu.
- **Credential recovery and 2FA** — the sign-in gate owns forgot-password, challenge, and enrollment
  dialogs; enrollment is skippable and never gates manuscript access. Reset links arrive as a query
  parameter on the backend-hosted editor and open a modal there.