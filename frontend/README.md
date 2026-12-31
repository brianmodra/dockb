# DockB Frontend

## Executive Summary

This is the guide for anyone working on DockB's editor: how to build and run it, which module owns
each part of the window, and why it is built that way. The editor runs in a browser or as an
Electron desktop app. Both talk to the server for signing in, editing documents and chapters,
import, and proofreading, whose warnings appear as squiggles the writer can right-click for
corrections. Purple squiggles mark actions turned into things and the sentences that break the
narrative perspective. A rule typed on a line of its own becomes a scene break. Selecting text
opens a popup of formatting buttons beside it, and Ctrl-I, Ctrl-B and Ctrl-U toggle italic, bold
and underline. A bar above the text names the chapter and switches between raw markdown, the
WYSIWYG editor and a preview of the chapter in an export template. A panel beside the text shows other chapters, the
characters in the scene, and paragraphs elsewhere that deal with the same thing. The writer can export the manuscript as a Word file and look at it before saving it.
The desktop app adds a local copy of the chapters on disk and can carry on working
offline, and its window shows DockB's own pages only. Administrators have a second, separate page that reports token
usage. The server keeps the manuscript and its history, and serves the editor from the same
address as its API so the sign-in cookie reaches every request.

The guide also records what a screenshot does not show: the menus and dialogs, the chapter list's
fields and its filters by point of view, mentions, speech or a wavering voice, the read-only reference shelf, the
response strip and its speaker dialog, how the raw and WYSIWYG views share one text, what happens
when the local copy and the server disagree, going offline, and signing out. It ends with the
commands and a map of the files. The writer-facing design is in `../README_markdown_editor_ui.md`,
and the server's side of each request is in `../src/dockb/controllers/README_API.md`.

## API client and session

The renderer is served **by the backend** at `/editor/`, not loaded from a local file. `src/main/main.ts`
builds that URL from `DOCKB_API_ORIGIN` (default `http://localhost:8000`) and loads it with
`loadURL`; when `VITE_DEV_SERVER_URL` is set it loads that instead, so `npm run dev` is unchanged.
Being same-origin with the API is what lets the `SameSite=Strict` session cookie reach the gated
routes and removes the need for both `credentials: "include"` and any CORS grant. `README_auth.md`
§4 has the reasoning.

The renderer talks to the backend through a typed client in
`src/renderer/api/`: `client.ts` (documents, chapters, chapter-document
lifecycle, reorder, leaving a chapter, app state, auth), `http.ts` (`ApiError` on non-2xx), and `session.ts`
(`checkSession`, `signInWithPassword`, `changePassword`, `signOut`, password-reset requests and
confirmation, 2FA verification, and enrollment). Auth types include `two_factor_enabled` and
`two_factor_method` on sessions and a `two_factor_required` sign-in result carrying the challenge.
Document attrs carry the stored `narrative_perspective` (empty means none), and
`getNarrativePerspectives()` fetches the fixed code/label choices the edit dialog shows.
`index.ts` wires the client into
`mountShell`: its API base is the relative `/api`, unless a `VITE_API_BASE`
build-time override is set.

Opening the system browser crosses the Electron sandbox through one vetted IPC
channel. `src/main/ipc.ts` accepts **only** `http:`/`https:` URLs on
`open-external` (rejecting `file:`, `javascript:`, and other schemes) and
registers `quit` to `app.quit()`. The preload exposes them as
`window.dockb.openExternal` and `window.dockb.quit`. Login stays server-side
(`README_auth.md` §6): the backend sets the HttpOnly session cookie.

The preload exposes the cache bridge (`chooseCacheDirectory`, `setCacheRoot`, `cacheRead`,
`cacheWrite`, `cacheDelete`, `cacheRename`, `cacheMoveDirectory`, `cacheList`). Every call is
sender-checked and confined beneath the chosen root, with real-path checks that reject symlink
escapes; the browser build has none of these methods. The preload also exposes
`window.dockb.getPathForFile`, `webUtils.getPathForFile`
by way of it, which is how the renderer learns the absolute path of a file the
user chose in a native dialog. Electron 32 removed `File.path`, so this is the
supported way to get one. It is the renderer's only route to a filesystem path, it
returns an empty string for a `File` not backed by disk so it cannot be used to
probe arbitrary paths, and a compromised renderer could learn the path of any file
the user picks — the user reviewed and accepted that.

### Importing a document directory

`File > Import…` reads a document directory the user picks and sends it to
`POST /api/import`; `layout/importDialog.ts` and `ApiClient.importDocument` own the
steps. Three things worth knowing that the code cannot say for itself:

- `webkitRelativePath` carries the picked directory's own name as its first
  segment, and the server needs that name — it is the shared first segment every
  part sits under, and it becomes the document's title. The renderer takes the name
  from that segment and checks it against the file's on-disk path.
- A directory whose path cannot be read is reported **before** the confirm dialog,
  so the user is never asked to confirm a form that was never going to send.
- The import does **not** open the imported document. The response carries
  per-chapter ids but no document id, so there is nothing to select; the document
  appears in `Open`, which re-lists each time it is used.

`layout/overlay.ts` owns the modal shape every dialog shares and
`layout/selectList.ts` the choose-then-confirm list the pickers use. A new dialog
should build on `openOverlay` rather than assembling its own.

### File cache

Electron's **Settings → File Cache** modal explains that the cache is a local copy, not the record:

> The 'file cache' is the directory where documents will be stored on your PC. This is a cache, not the actual storage.
>
> The documents are stored in a database and with versioning, on the remote server.

Its one button, **Choose the file cache directory**, opens the native directory picker. The same
modal opens on startup when no directory is set, with no Cancel; from the cog it may be cancelled.
The chosen path is saved under `dockb.fileCacheDirectory` in localStorage and pushed to the main
process as the confined cache root. Cached files mirror the store as
`<document title>/<Act X | Act None | Characters>/<chapter title>.md`, with illegal filename
characters deterministically replaced; `""` act means `Act None`, a bare `"II"` becomes `Act II`,
and a `Character` chapter sits in `Characters/`.

`state/fileCache.ts` owns the bridge and the two dirty levels. Loading a chapter rewrites its cache
file; editing schedules a 5-second debounced cache write that never clears the backend-dirty state
shown by the save icon. If the cached copy differs from the server, the editor asks: "The cached
copy of this chapter differs from the server. Save the cached text to the backend first, or replace
it with the server version?" **Save to backend** PUTs the cached text before rewriting the cache
from the response; **Overwrite cache** drops the cache edits. Structural changes are mirrored after
the backend accepts them, and no cache work happens in browser mode.

### Offline mode

The desktop editor can work without the backend once a file cache directory has been chosen in
Settings → File Cache. Browser mode has neither a file cache nor an offline toggle: it keeps
making backend requests, and failed requests there are reported normally.

`layout/menubar.ts` puts a connectivity button immediately left of the username: a blue globe
when online and a red unplug when offline. Clicking it opens a **Go offline?** or **Go back
online?** confirmation with Yes/Cancel. A failed backend request in the desktop app offers the
same switch; while offline, further failures are reported but do not re-prompt. Going offline
first flushes pending file-cache writes and downloads every chapter of the open document that is
not already cached.

While offline, chapter loads read cached canonical markdown, and chapter saves write only to the
cache and leave the chapter dirty so it is uploaded on reconnection. A chapter with no cached
copy reports "Chapter is not available offline." All backend writes are disabled offline:
chapter structure actions, document settings, dictionary adds/removes (including in a dialog
already open), import/open/delete, AI prompts, app-state persistence, proofreading checks and
scheduling, language changes, and glossary adds. Going back online flushes pending cache writes,
uploads every backend-dirty cached chapter of the current document, reloads the active chapter,
and only then switches the icon back to online; a failed upload leaves the editor offline.

Once the backend accepts a structural change, the file cache follows it: chapter rename, renumber,
move, and delete move or remove the matching cached files, including between act directories when
a move adopts a new act. A document rename moves the cached directory and a document delete
removes its files; when nothing has been cached yet there is no local directory to move.

## Commands

Run these from `frontend/`:

- `npm run dev` — Vite dev server on :3000, proxying `/api` to :8000.
- `npm run build` — type-check (`tsc`) and build the renderer (`vite build`)
  and the Electron main/preload (`tsc -p tsconfig.node.json`).
- `npm test` — Vitest run (jsdom).
- `npm run lint` — ESLint.
- `npm start` — run the built Electron app (`electron .`). The backend must already be serving
  on `:8000`; the window loads the shell from it, not from disk.

## Colours

`src/renderer/palette.css` declares every colour the editor uses, and `styles.css` imports it and
refers to its variables only, so a new colour goes into the palette first. The accent families
(red, blue, indigo, mauve, plum, ochre, bronze, forest, sage, teal, stone) and their light, bright,
light-bright, dull and greyed variants match the RMP card palette. Azure is this editor's own family. Every
family also has a very-light variant, for a background that light-bright marks stand out on, and a dark one. Surfaces, text and shadows that belong to no family have names
for their role. The `--color-*` role variables at the end of the palette are what components name
when the colour stands for a purpose, such as `--color-danger`. The connectivity icon strokes in
`currentColor`, so its online and offline colours live in `styles.css` too.

Buttons (`.btn` and `.modal-button`) follow the RMP button colours. Each button kind names an
accent family — stone for plain buttons, azure for primary, secondary and ghost, red for danger —
and the state picks the variant: the accent when idle, bright when armed or highlighted from the
keyboard, light when hovered, dull while pressed, greyed when disabled. A primary button
(`.btn--primary`, `.modal-button.is-primary`) is the action Enter takes, so it is always armed.
Light and greyed faces are too pale for white text, so hovered and disabled buttons use dark ink.
Modal buttons and text boxes are rounded rectangles of the same `--radius`; a focused text box
darkens its border. A button row wraps when crowded and always keeps a gap from whatever sits
above it, so stacked rows never touch. Selected and current rows in lists use the light-bright
variant (`--accent-light-bright-azure`), which is pale enough for a row background.

## Window layout

The shell lives in `src/renderer/layout/` and matches
`../README_markdown_editor_ui.md`. Modules:

Panels keep the dividers grippable: `layout.ts` clamps every panel to a 10px
minimum (left panel 120px, message console 24px); the right panel starts at the
same width as the chapter list (240px) and shrinks back to its 10px floor.

A divider rests slightly whiter than the panels on either side, so it does not read as a
scrollbar, and turns green only while it is dragged. Its Lucide grip icon (`gripIcons.ts`) sits in a
button whose outline and fill appear only on hover or keyboard focus. The divider is 12px wide to
grab and to fit that button, but only its middle third is painted.

The edit area is a sheet of paper in a narrow `--accent-very-light-ochre` margin. The sheet is part of what scrolls, so its
texture and borders move with the text, and its top and bottom borders show only at the ends of the
chapter. `.edit-sheet` is the sheet in WYSIWYG mode and CodeMirror's `.cm-content` in raw mode. The raw
sheet is plain white with a border. The WYSIWYG sheet
shows `assets/stain_halftone_tile_25.jpg` tiled at 50% opacity, with a 1px line of uneven grey
(`assets/uneven-line.svg`) outside its border and a shadow to the right and below. The shade over it,
from white at the top left to a subtle grey at the bottom right, stays still.

- `layout.ts` — window chrome, panel seams, mode, the menubar save button (shown
  while the buffer is dirty), menubar username button (user menu, raw-markdown gating), message sink, and the AI chat line: a textarea at the bottom of the
  message panel (greyed "Prompt AI here" placeholder, a sparkles icon in its top-right corner) that is a whole number of
  text lines high — about one third of the panel by default, auto-extended as
  the typed text needs more lines, and the whole panel (24px floor) when the
  panel is one line high. Above it the message log keeps an earlier-messages
  scrollback (`data-testid="message-log"`), hidden at that floor and scrolling
  once the messages outnumber the panel; the log always shows its newest line
  (a pushed message of several text lines lays out one log line each). Enter
  (without Shift, non-empty) submits the prompt: the typed text moves into the
  log as its newest line, the box clears and keeps focus, and `main.ts` sends
  it via `ApiClient.sendPrompt` (`POST /api/ai/chat`, key held server-side),
  appending the model's reply to the same log (a reply in the response syntax is
  shown in the response area instead; see `src/renderer/layout/README_response_area.md`),
  and reporting failures to it. A prompt starting with `/` is a command
  (`promptCommands.ts`) and is never sent to the model; an unknown one lists the commands. What follows the name is the command's argument.
  While a word starting with `/` at the start of a line is typed, the response area lists up to
  five commands it could become (`promptCompletion.ts`), in the order the commands are listed,
  ignoring case, the first highlighted in blue. Focus stays in the chat box: the up and down
  arrows move the highlight, wrapping round, and Enter puts the highlighted command in place of
  the typed word without running it, so a second Enter runs it. Typing narrows the list; Escape,
  leaving the box, or a word that matches nothing or is already a whole command closes it.
  With no list open, the up arrow puts the last prompt or command back in the box without running it
  (`promptHistory.ts`). Pressing it again goes further back, and the down arrow comes forward, ending with
  the text that was being typed. In a prompt of several lines the arrows first move between the lines. The
  prompts are forgotten when the app is closed.
  `/analyse-chapter-mentions` (`analyseChapter.ts`) saves the open chapter if it has local changes, and stops
  if that save fails. It then keeps the chapter greyed out and read-only while
  `POST /api/chapters/{id}/analyse` runs, and afterwards reads the chapter, the document's mentions
  and the chapter list again. Other chapters stay editable meanwhile. A failed analysis unlocks the
  chapter and is reported. The chapter is read again without the file cache's question, because the
  cached copy differs only by what the analysis wrote.
  `/analyse-pov` (`analysePov.ts`) sends the paragraph holding the caret, saved or not, with the paragraph
  before it as context, to `POST /api/ai/analyse-pov`. The problems are listed in the response area and
  marked in the text (`../README_markdown_editor_ui.md` §5, "Marked text"). It needs the WYSIWYG view and a
  narrative perspective set on the document. An answer for a chapter that is no longer open is dropped,
  and one for a paragraph edited meanwhile is listed without marks.
  `/analyse-chapter-pov` (`ChapterPovAnalysis`, same file) asks about every paragraph of the open chapter,
  analysed before or not, and marks each batch as it arrives. Progress and the number of problems
  go to the message log, not the response area, because its spinner would hide the chat box for the whole
  run. The chapter stays editable and can be left: the answers are remembered. A failed batch ends the
  run, and running the command again starts from the first paragraph.
  `/analyse-voice` (`analyseVoice.ts`) analyses the voice of the character named after it, or of every character,
  and describes them in the response area. It sets no filter. **Analyse voice** on a character chapter's
  context menu does the same for that character and then sets the Voice filter to them, whose explanation appears
  below the description. Progress goes to the message log every time a group of lines has been scored, so the
  chat box stays usable. Opening another document stops the reports but not the analysis.
- `ignorePov.ts` — the buttons that ignore a sentence's point-of-view problems and stop ignoring them
  (`PUT /api/ai/ignored-pov-sentences`). Every problem arrives with its `ignored` flag: the editor view
  leaves ignored ones unmarked, and `/analyse-chapter-pov` leaves them out of its count.
- `rememberedPov.ts` — `showRememberedPov` marks the problems the server remembers from earlier analyses
  (`POST /api/ai/pov-results`). It runs when a chapter opens, after a save, and when the document's
  perspective or the chapter's POV character changes, because those decide which analyses still count.
- `editPanel.ts` / `wysiwyg.ts` — CodeMirror raw and ProseMirror WYSIWYG views
  of the same canonical buffer; dirty = buffer vs last canonical, where the
  front matter (edited in the raw view, carried by both), paragraph layouts and `data-speakers` corrections count too (`layoutSignature`), so a
  quote-only or correction-only change is still saved. The WYSIWYG view reads each quote's
  derived `<span speaker utterance>` as a mark and drops it on save, and keeps each paragraph's
  `data-speakers`; `speakerDialog.ts` is the speaker dialog the response strip opens (see
  `src/renderer/layout/README_response_area.md`). The canonical side's signature is read from the same paragraphs the
  loaded doc has — a file's trailing newline shows as an empty final paragraph
  there too, so a freshly loaded writer-canonical file is clean and switching
  chapters does not save it. Inside a paragraph's span the saved text never holds a blank line, which the server
  would read as the paragraph's end, and a paragraph whose text is all deleted is not saved.
  Right-clicking a proofreading squiggle (or pressing
  Enter with the caret inside one) hands the diagnostic to the response strip to
  offer its corrections; selecting text opens the formatting popup beside it
  (see `layout/README_format_popup.md`); a quoted paragraph renders
  indented (`4ch`) and its span carries `data-layout-kind="quoted"` and
  `data-layout-variant` in the canonical text (legacy `data-quote-type` is still
  read). Inline formatting is one ProseMirror `format` mark: the editor parses
  nested `<span style>` runs into marks and writes merged marks back as spans,
  treating a span without `style` as plain text inside the formatting around
  it. Underline is written as `text-decoration: underline`, apart from the
  `font-style`, so text can be italic and underlined at once; an old
  `font-style: underline` still reads as underlined. Italic, bold and underline
  toggle: when all of the selected text already has one it comes off, and
  otherwise the whole selection takes it. Ctrl-I, Ctrl-B and Ctrl-U toggle them
  on the selection; with nothing selected they do nothing. The backend's `<span character>` around a character name becomes a
  `characterName` mark, used for hover highlighting (see
  `src/renderer/layout/README_right_panel.md`) and never written back,
  while a fresh load keeps unformatted canonical text byte-identical. While a save
  or load is in flight the panel is greyed (`is-busy`) and frozen: clicks turn
  away, both editors read contenteditable=false, and focus leaves the buffer,
  until the operation completes or fails. The raw view
  shows the canonical file as stored (YAML front matter and `<span>` markup
  intact); the WYSIWYG view derives its display from `chapterBody` (front
  matter and span tags removed, entities unescaped), so it never shows markup
  HTML. Save emits canonical form: the front matter is kept verbatim and each
  paragraph is re-wrapped in its `<span data-par-id>` (ids are carried in the
  paragraph attrs; a duplicated id falls back to a span-free paragraph).
  `plainContent()` returns the loose body, which is what the dirty check
  compares against the loaded canonical — changed text is dirty, a different
  id assignment alone is not. Switching modes while clean restores the
  canonical text; a dirty buffer is carried over as typed.

  A switch keeps the caret in the same place in the text (`modeSwitchCaret.ts`). The place is the
  caret's paragraph, found by `data-par-id` or else by its position in the chapter, and the number of
  characters the WYSIWYG view shows before the caret. The raw side counts past span tags and
  entities, and past the backslash of a line-break escape, which WYSIWYG hides. The new view is then
  scrolled on the next frame, once it has a layout, so the caret sits as far down it as it did in the
  old one. The caret is kept between a tenth and nine tenths of the way down, so it always shows.

  The WYSIWYG renders each paragraph span as one block: sentence lines are
  joined with a single space (`wysiwyg-sb` mark) so they wrap together, a
  trailing backslash hides the escape and keeps the line break (`hardBreak`),
  and the blank-line paragraph delimiter shows as a single line gap. Paragraphs
  carry their preceding blank-line count in `blanksBefore`, so
  `bufferToDoc`/`docToString` round-trip the buffer byte-for-byte until an
  edit.

  A scene break is a `sceneBreak` block between paragraphs, drawn as a centred
  `* * *`: it holds no text, so the writer selects it and deletes it whole. It is
  read from `<hr data-scene-id="…">` and from a typed rule line (`---`, `***`,
  `___`, `* * *`, or longer); a rule line inside a paragraph splits it, as the
  server does. It is written back as the `<hr>` with its id, or as `---` when
  the editor made it, for the server to give an id on save. Pressing Enter in a
  paragraph whose whole text is a typed rule replaces the paragraph with a
  break and puts the caret in a new paragraph after it. The break's id is
  `sceneId`, not `id`, so code that looks up paragraphs by id never finds it;
  code that walks the paragraphs' text sees it as an empty paragraph. The plain
  text the dirty check compares shows it as `* * *`, and the chapter's word
  count leaves it out. Native browser spellchecking is off; the editable carries a `lang`
  attribute (default `en-US`) for accessibility. On startup the editor asks
  `GET /api/check/languages` for the writer's saved language (or the backend's
  `default`) and checks against it, and the Settings → Language… dialog switches
  the language the backend proofreader checks against and saves the choice per
  account (the endpoint and diagnostics are described in
  `../README_markdown_editor_ui.md` §5 and `../src/dockb/controllers/README_API.md`).
- `proofreading.ts` — `ProofreadingController` debounces backend checks of the
  cursor's paragraph (~500 ms), aborts the previous request, and drops replies
  whose paragraph text or document has changed. It decorates the WYSIWYG text
  with severity squiggles, and right-clicking one asks in the response strip: a
  line naming the word and its message, at most five replacements, and
  **Add to dictionary**. A replacement is one ProseMirror
  transaction (the next save is still the only file write); adding a word posts it to
  *this document's* glossary (`POST /api/documents/{id}/glossary`)
  and re-checks immediately. A quote diagnostic whose partner sits in the same paragraph also
  offers **Fix “ … ”**, which rewrites both quotes to matching curly quotes in one transaction.
  The dictionary view (`Settings → Dictionary…`) is
  where the whole list is seen and edited; no word reaches LanguageTool's shared dictionary.
- `wordNotes.ts` — `WordNotesController` keeps the marked words of the whole chapter up to date
  (`../README_markdown_editor_ui.md` §5, "Marked text"). It keeps the server's notes by paragraph
  text, so each pause sends only the paragraphs that changed. `WysiwygView.setWordNotes` draws them
  without looking at a note's kind, so a new kind from the server needs no change here.
  `WysiwygView.setPovProblems` draws point-of-view problems the same way. The view shows what every
  mark under the pointer says in its own `.note-tooltip`, fixed
  above the first line of the mark, or below its last line when the window has no room above; a scroll of the wheel hides the tooltip, which would otherwise
  stay put while the text moved.
- `characterAttributes.ts` / `attributesDialogs.ts` — the forms behind the chapter list's **Chapter attributes**
  (`../README_markdown_editor_ui.md`, "Attributes"). `EditPanel.showSavedFrontMatter` swaps only the front
  matter block, in the buffer and in the clean baseline, so unsaved text and its undo history survive.
- `rawProofreading.ts` — maps the canonical paragraph under the raw cursor onto
  the text the writer sees: front matter and span lines are skipped, inline span
  markup stripped, entities decoded, and sentence line breaks kept. The
  controller's offsets then become CodeMirror lint markers; right-clicking one
  opens the same strip actions, and its replacement edits the canonical buffer in
  place.

Panels are built with `createElement`/`textContent` — no user data enters the
DOM as HTML.
- `chapterBar.ts` — the bar above the text (`../README_markdown_editor_ui.md` §5, "Chapter bar"), owned by
  `EditPanel`. A click on a tab only asks for a mode: `AppLayout.setMode` decides, because it knows whether raw markdown
  is enabled, and `EditPanel.setMode` then highlights the tab.
- `chapterPreview.ts` — what the Preview tab shows (`../README_markdown_editor_ui.md` §5, "Preview"). The preview is not a
  `Mode`: it covers the editor, which keeps its mode, text and selection underneath. The position in the chapter is
  recorded before the editor is hidden and not again until it is shown, because hidden text has no layout to measure.
- `menubar.ts` — File (Open, Import…, Info, Word frequency…, Export…, Delete ▸ Document) on the left; Settings
  (Document…, Language…, Dictionary…, Chapter list…, Export templates…) is the cog in the right-aligned group. `layout.ts` puts the save button before the cog and the username after it: the
  save button appears only while the buffer is dirty, carries the tooltip "Save the chapter", and
  calls `onSave`; the username is a menu label (a `user-round` icon and the name) whose click opens
  a dropdown with **Sign out**, **Settings** and, for an administrator, **Admin**, exactly like the File and Settings menus.
  Dropdowns and nested submenus dismiss on
  outside click or Esc. **Sign out** and **Admin** route through `state/quit.ts`'s `confirmUnsaved`, so they
  share one unsaved-buffer question.
- `leftPanel.ts` — chapter list, context menu, rename/delete/move/renumber/POV.
  Manuscript chapters group under act headers; `Character` chapters sit in a
  Characters section after the acts. Move only offers drop slots inside the
  mover's category. **Renumber** asks once, then renumbers every act chapter of
  the document in their current order (`POST /api/chapters/renumber`), counting
  from 1 or from 0 when the dialog's box is ticked —
  the title's number is rewritten in place and the list reloads. A list reload
  (after a rename, move, renumber, or POV change) keeps the selected chapter
  selected; another document, or a deleted chapter, leaves nothing selected.
  The chosen chapter list fields follow each title in parentheses in amber,
  comma-separated and always POV first, then word count, then the percentage of the manuscript
  before the chapter: `Opening 1 (Jael, 2314, 07%)`.
  A row with nothing to show has no parentheses; POV only ever exists on
  manuscript chapters. A save updates them in place from the saved text (`chapterText.ts`),
  without fetching the list, so collapsed acts stay collapsed.
  The selected row draws its title and number in green on pastel blue.
  Clicking a
  chapter selects it **and** loads its text into the editor (via `onEdit` →
  `editPanel.open` → the `.../document` GET); a dirty buffer is saved first, and
  a failed save keeps the editor on the open chapter rather than losing the
  text. Re-clicking the
  chapter already shown saves and reads nothing. **File ▸ Info** opens a
  modal showing the whole document's word count, read from
  `GET /api/documents/{id}/info`. The panel is shaded paper
  and its text is 18px unless the user settings say otherwise
  (`Layout.setEditorFontSize`). Raw mode uses Courier Prime, loaded in `index.html`. WYSIWYG mode uses
  the font chosen in the user settings: Courier Prime, Andrea Typed (the default), Victoria
  Typewriter, Splendid 66, Monospace, JMH Typewriter, Alte Haas Grotesk, Liberation Sans or Latin Modern Sans, all but the first from `assets/`. `Layout.setEditorFont` puts the choice on the edit area
  as `data-editor-font`, and `styles.css` maps that to `--font-wysiwyg`. Courier Prime also draws
  the characters a chosen font lacks, such as Andrea Typed's accented letters and Splendid's
  hyphen, and the browser slants a font that has no italic. When a POV is set on the open chapter the
  shell refreshes the buffer's pov line in place, so the next save carries it.
  **POV** (manuscript chapters only) opens a name modal: Enter applies a
  match, or — when only part of a name matched — replaces the typed text with
  the suggested character's title and prints the warning, staying open; an
  empty name clears. Save/read warnings (an invalid or dangling `pov`) pop a
  warning dialog. Exposes the selected chapter and a reload that keeps the
  selection. The AI's reply buttons edit in the same panel:
  `EditPanel.selectSentence` (see `layout/README_response_area.md`) opens the
  chapter the reply named and selects one of its sentences, or a whole
  paragraph, in the WYSIWYG view.
- `rightPanel.ts` — the read-only reference shelf: a tab strip over one chapter,
  rendered read-only from its markdown file. Writer-added tabs (from the chapter
  list's `Read-only view` menu item or a response-area button) persist until
  closed with their `×`; the automatic character tabs follow the characters the
  paragraph under the cursor mentions, replaced as the cursor moves. See
  `src/renderer/layout/README_right_panel.md`.
- `relatedParagraphs.ts` — the lower half of the right panel, for a book indexed for search by meaning: the paragraphs of
  other chapters that deal with the same thing as the one under the cursor, and the button that leads back after one is
  opened. See `src/renderer/layout/README_right_panel.md` §7.
- `documentPicker.ts`, `signInGate.ts`, `modals.ts` — start-up, confirm, document-edit and
  user-settings dialogs (the delete/document-edit flows live in `main.ts`). The sign-in gate carries
  a **Forgot password?** button and routes a `two_factor_required` result to the challenge dialog.
  The
  document-edit modal carries title, author, the name for an export's running header (empty follows the author),
  the quotes its dialogue uses, and a narrative-perspective
  select built from `getNarrativePerspectives()`; Settings → Document is its only entry point. The user-settings
  modal (`userSettingsModal`) carries the editor font and its size, saved as `editor_font` and `editor_font_size` in app state,
  the quotes new documents use, saved as `dialogue_quotes`, and the "Enable raw markdown mode" checkbox, which gates the
  raw tab. Its value is saved as `raw_markdown_enabled` in app state (when online) and
  restored at start-up before the stored edit mode, which a disabled raw mode would refuse. When `getMe()` reports two-factor on (and the editor
  is online), it also shows **Remove two-factor authentication**, which opens
  `openTwoFactorRemoval` in `twoFactor.ts`: that dialog asks for a current code — mailing one first
  for email two-factor — and posts it to `/api/auth/2fa/disable`. The removal is immediate on the
  server, so the settings dialog's Cancel does not undo it.
- `passwordReset.ts` — the **Forgot password?** request dialog posts the account address and reports
  that a 24-hour link has been emailed, plus the reset dialog opened by
  `/editor/?reset-password=<token>`; it checks that the two new-password entries match, confirms the
  token, and asks the writer to sign in.
- `twoFactor.ts` — the challenge dialog names the configured method and verifies the code, and the
  enrollment dialog offers TOTP or email OTP after interactive logins. TOTP enrollment shows the
  secret, provisioning URI, and a QR code rendered with `qrcode`; email enrollment can resend a
  fresh five-minute code. **Not now** skips enrollment without gating the editor.
- `editorSearchBar.ts` — the search bar under the editor's text. `EditPanel` runs the search and the
  steps on whichever view is showing: `rawSearch.ts` marks the raw view and `wysiwyg.ts` the other,
  both by `wordMatch.ts`, or by `characterSearch.ts` when the one typed word names a character in
  `LeftPanel.characters()`. `main.ts` handles Ctrl+F.
- `wordFrequencyDialog.ts` — the Word frequency dialog and the menubar button that brings it back.
  Hiding it takes it off the page, so Ctrl+F and other checks for an open dialog do not see it.
  `LeftPanel` runs the Word filter for a clicked entry and says when the document changes.
- `chapterFilterBar.ts` — the filter bar across the top of the chapter column, which stays
  in view as the list scrolls: a method pulldown (blank, POV, Mentions, Spoken, Voice, Word), a character name box
  and a Lucide `list-filter` icon button with the tooltip "Filter chapters" (Enter in the box
  does the same), then an X button that clears the filter. `LeftPanel` resolves the name with
  `GET /api/documents/{id}/characters/match`, so it matches exactly as the POV dialog does,
  ignoring case and accents ("jon" finds "Jón"). A
  match puts the character's title in the box and lists only the manuscript chapters whose POV
  is that character (POV), whose mentions rollup names it (Mentions), or whose `spoken` list
  names it as the chosen speaker of a quote (Spoken); acts left empty and the
  Characters section are hidden. No method, or a name that matches nobody, blanks the bar and
  lists every chapter. The filter survives a reload of the same document, and is cleared by
  opening another document and by starting a Move, whose drop slots need every chapter shown.
  Offline, Filter reports "Unavailable offline." A chapter whose mentions have not been
  evaluated yet matches no Mentions filter. A Mentions filter's character title goes to
  `EditPanel.highlightFilteredMentionsOf`, which marks that character's paragraphs
  (`filtered-mention`) in every chapter the editor opens until the filter clears. A Spoken
  filter's title goes to `EditPanel.highlightFilteredSpeechOf`, which marks the text inside
  each speaker span titled with that character (`filtered-speech`), the quote's words only.
- `voiceFilter.ts` — what the response area says about a Voice filter, and the notes and chapters it takes from
  `GET /api/documents/{id}/voices`. `EditPanel.markWaveringLines` marks the lines by the utterance of their speaker
  span (`wavering-line`) and shows each note in the tooltip that marked text shares. Editing a marked line takes its
  mark away, because the note is about the words as they were.
- `chapterListSettings.ts` — the Chapter list dialog (Settings ⚙ → Chapter list…):
  checkboxes for POV and Word count. The choice applies at once and is saved per user as
  `chapter_list_fields` in app state (when online); before the first choice the list shows POV.
- `exportDialog.ts` — the export dialog (File → Export…, and **Export…** on a manuscript chapter's context
  menu), specified in [`README_export.md`](../README_export.md#what-the-writer-sees).
- `wordPreview.ts`, `templatePreview.ts` — a Word file shown read-only in a dialog, for an export and for a
  template. `WordPages` is the part the dialogs share with the Preview tab: it builds, shows the pages, and drops a build that a newer one has overtaken. The file is rendered in a shadow root by `docx-preview`, which is imported only when a preview opens.
  `splitPages.ts` then splits text too long for a page, at the places `pageBreaks.ts` works out,
  after `lineSpacing.ts` has corrected the spacing of the lines and `dropCaps.ts` the height of drop caps.
- `templatesDialog.ts`, `templateForm.ts`, `templateFields.ts` — the Export templates dialog
  (Settings ⚙ → Export templates…) and the form for one template, specified in
  [`README_export.md`](../README_export.md#templates). `templateFields.ts` lists every setting, and the
  form is built from it, so a setting added to a template needs only an entry there. The form keeps
  lengths in millimetres whatever unit it shows, so that switching units never changes a value.
- `contactDialog.ts` — the writer's contact details, opened from the user-settings modal.
- `languageSettings.ts` — the Language dialog (Settings ⚙ → Language…): a
  scrollable proofreading-language list with Cancel/Apply; the list comes from
  `GET /api/check/languages`, with the built-in list as the offline fallback. The
  chosen code is applied via `EditPanel.setLanguage`, passed to backend checks,
  and saved with `PUT /api/check/language` so it survives a restart; a failed
  save leaves the editor on the chosen language for the session. The browser's
  native spellchecker is disabled in both the Electron session and the editables.
- `spinner.ts` — `createSpinner()` builds the animated Lucide `loader-circle` icon
  (`spinning-loader` class) for any busy state; the response area's wait line uses it.
  Response buttons use the shared `.btn` classes from `styles.css`.
- `state/` — app-state persistence, start-up restore, the file cache, connectivity, and the one
  unsaved-buffer prompt shared by quit and sign-out.

### Error reporting

All user-facing failures go to the terminal log (`log.ts` `reportError`) **and**
the message panel (`onMessage`).

### Startup and sign-out

`mountShell` asks `GET /api/auth/config`, which always reports `login_required: true`,
so the sign-in gate is always shown; the username comes from `/api/auth/me` and is
shown in the menubar. The gate itself is `layout/signInFlow.ts`'s `ensureSignedIn`,
which resolves the whole question in one place: an existing session if there is one,
otherwise `signInGate.ts`'s username/password form, and then `changePasswordDialog.ts`
if `/api/auth/me` reports a password change is owed.

Each pass also starts a `state/sessionKeeper.ts` `SessionKeeper` with the session's
`sessionExpiresIn`: in the cookie's last five minutes, the writer's first key press, click or scroll
calls `refreshSession()`. A 401 from any request outside `/api/auth/` reaches the handler set with
`setUnauthorizedHandler` (`api/http.ts`), which runs `signInAgain` over the open editor: the same
writer carries on with their unsaved work, a different writer reloads the page so they never see
the previous one's chapter, and a cancelled gate leaves the editor signed out until the next request.

`boot` runs that as a loop rather than once: each pass takes a session, starts the editor
up on it, and waits for **Sign out** (the user menu, opened from the menubar username) to end it.
Two things break the loop instead — a gate
the user cancels, and a logout the server refuses — and neither hands control back to a gate that
the next request would walk straight back through. The entry itself does nothing until a session
exists, so it cannot be asked to sign out of something the editor was never in. What sign-out
clears, and the prompt it asks first, are specified in `../README_markdown_editor_ui.md` §8–§9.

The gate is **password-only** — there are no provider buttons (`README_auth.md` §7),
so an account that exists only through OAuth needs `dockb users set-password` before
it can open the editor. The backend's OAuth routes are unchanged and still work by
URL; only this screen stopped offering them.

`signInFlow.ts` resolves the whole credential sequence: an existing session, otherwise the
username/password gate, a 2FA challenge when the login response asks for one, a password change when
one is owed, and a skippable no-2FA enrollment offer after an interactive login. A link to
`/editor/?reset-password=<token>` opens the reset dialog from `main.ts`; after a successful change
the message panel tells the writer to sign in with the new password.

A first-time user signs in twice. Changing a password stamps the account's credentials
and refuses every session older than the stamp, including the one the change arrived
on, so the flow presents the sign-in gate again rather than continuing on a dead
session. The new password is never held in memory to post a second time — the user
types it. Both dialogs render a refusal inline, above the buttons, and clear the
password field on failure so a wrong guess does not sit in the DOM; the username
survives, because a mistyped password is no reason to retype the name. Then it runs
`runStartup` (restore last document, or pick one); File → Open opens the same
select-document picker (`documentPicker.ts`
`openDocumentPickerConfirm`) and loads the chosen document. File → Delete manages whole documents
(delete with confirm); Settings → Document edits the open document's title, author, narrative
perspective, whether AI finds its characters and speakers every night, whether its point of view is analysed every night, and whether that analysis may suggest fixes; the chapter list's context menu renames the selected chapter. Mode, panel widths, and
last document persist via `GET/PUT /api/app/state`. Raw markdown mode is off by default and is
enabled for the session from the user settings, which also disables the raw tab while off.

## Layout

- `src/main/main.ts` — sandboxed `BrowserWindow`; removes the default Electron
  menu (`Menu.setApplicationMenu(null)`); loads the Vite URL or the backend's `/editor/`. The window never
  leaves that URL's origin and opens no second window, because any page in it gets the preload's access to
  the file cache. Links to other sites go through `openExternal`.
- `src/main/preload.ts` — `window.dockb` (`platform`, `openExternal`, `quit`, cache bridge).
- `src/renderer/` — `index.ts` wires the `ApiClient` and mounts the shell;
  `main.ts` builds it; `api/` is the backend client.
- `src/renderer/admin/` — the administrator's token usage page, `admin.html`, a second entry of the build.
  `adminPage.ts` signs in and decides what the visitor may see, `usageReportView.ts` joins the filters to the
  report, and `period.ts` turns a chosen period into instants. It shares `api/`, the sign-in dialogs and `styles.css`
  with the editor, and must not import the editor itself, so that the page stays small. What it shows is in
  `../README_token_usage.md` §5.
- `vite.config.mts` — Vite/Vitest, :3000, `/api` proxy, and the two pages to build.
- `tests/` — Vitest (jsdom).
