import { Transaction, EditorState, Compartment, type Extension } from "@codemirror/state";
import { EditorView, lineNumbers, keymap } from "@codemirror/view";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";
import { syntaxHighlighting, defaultHighlightStyle, indentOnInput } from "@codemirror/language";
import {
  forEachDiagnostic,
  setDiagnostics as setLintDiagnostics,
  type Diagnostic as CodeMirrorDiagnostic,
} from "@codemirror/lint";
import type { ApiClient } from "../api/client";
import type { ChapterListRow, DocumentContentResponse } from "../api/types";
import { reportError } from "../log";
import type { CacheChapter, FileCache } from "../state/fileCache";
import { countWords } from "./chapterText";
import type { ProofreadingDiagnostic } from "../api/types";
import {
  mapRawProofreadingDiagnostics,
  rawProofreadingParagraphAt,
  rawProofreadingParagraphFor,
  rawProofreadingText,
} from "./rawProofreading";
import {
  type CaretSpeaker,
  WysiwygView,
  chapterBody,
  frontMatterOf,
  isFormatToggle,
  isParagraphLayout,
  layoutSignatureOf,
  speakerEntryIn,
  type ProofreadingParagraph,
  type FormatPatch,
  type MarkedPovSentence,
  type NoteSpec,
  type PovProblemsFor,
  type SelectionContext,
  type WysiwygDiagnostic,
  screenTopOf,
} from "./wysiwyg";
import { ChapterBar, type Mode } from "./chapterBar";
import { frontMatterFields } from "./characterHeader";
import type { ChapterPreview } from "./chapterPreview";
import type { ChapterView, ChapterViewStore } from "../state/chapterViewStore";
import { rawPointAt, rawPosOf } from "./chapterViewPoints";
import { unbrokenAttributes } from "./rawAttributeWrapping";
import { rawCaretPlace, rawPosOfPlace, scrollTopKeepingCaretAt, type CaretPlace } from "./modeSwitchCaret";
import { openModal } from "./modals";
import { EditorSearchBar } from "./editorSearchBar";
import { FormatPopup } from "./formatPopup";
import type { ResponseButton } from "./responseArea";
import { characterQueryFor, type SearchQuery } from "./characterSearch";
import { rawSearchField, rawSearchMatches, setRawSearchWords } from "./rawSearch";
import type { WordNotesFor } from "./wordNotes";
import { type SearchSteps, type WordRange, searchSteps } from "./wordMatch";

export type EditPanelApi = Pick<ApiClient, "getChapterDocument" | "saveChapterDocument">;

export interface CacheContext {
  documentTitle: string;
  chapter: CacheChapter;
}

export interface EditPanelOptions {
  api: EditPanelApi;
  fileCache?: FileCache;
  cacheContext?: (chapterId: string) => CacheContext | null;
  offline?: () => boolean;
  onMessage?: (text: string) => void;
  onWarning?: (text: string) => void;
  /** Hears a chapter just saved, and its saved text. */
  onSaved?: (chapterId: string, savedText: string) => void;
  onDirtyChange?: (dirty: boolean) => void;
  onChangeCount?: (count: number) => void;
  onSelectionActions?: (context: SelectionContext) => void;
  onSelectionChange?: () => void;
  onDiagnostic?: (diagnostic: WysiwygDiagnostic) => void;
  /** Right-click on a sentence marked for its point of view. */
  onPovProblem?: (marked: MarkedPovSentence) => void;
}

export class EditPanel {
  readonly element: HTMLElement;

  api: EditPanelApi;
  fileCache?: FileCache;
  cacheContext?: (chapterId: string) => CacheContext | null;
  offline?: () => boolean;
  onMessage?: (text: string) => void;
  onWarning?: (text: string) => void;
  /** Hears a chapter just saved, and its saved text. */
  onSaved?: (chapterId: string, savedText: string) => void;
  onDirtyChange?: (dirty: boolean) => void;
  onChangeCount?: (count: number) => void;
  onSelectionActions?: (context: SelectionContext) => void;
  onSelectionChange?: () => void;
  onDiagnostic?: (diagnostic: WysiwygDiagnostic) => void;
  /** Right-click on a sentence marked for its point of view. */
  onPovProblem?: (marked: MarkedPovSentence) => void;
  onEditActivity?: () => void;
  /** Hears that the marks on the text were drawn again. */
  onMarksDrawn?: () => void;
  /** Where each chapter's position is remembered; null keeps nothing. */
  viewStore: ChapterViewStore | null = null;
  /** Called with each chapter the writer opens, once its text is loaded. */
  onOpened: (chapterId: string) => void = () => {};
  /** Called with the mode of the tab the writer clicks; `setMode` then shows it. */
  onModeChosen: (mode: Mode) => void = () => {};
  private view: EditorView;
  private readonly scroller: HTMLElement;
  private readonly formatPopup = new FormatPopup();
  private shiftSelectionTimer: ReturnType<typeof setTimeout> | undefined;
  private viewTimer: ReturnType<typeof setTimeout> | null = null;
  /** Counts jumps to a chosen place, so a scroll restore that is still waiting gives way to one. */
  private jumpCount = 0;
  private readonly wysiwyg: WysiwygView;
  private readonly rawHost: HTMLElement;
  private readonly wysiwygHost: HTMLElement;
  private mode: Mode = "wysiwyg";
  private chapterId: string | null = null;
  private cachePath: string | null = null;
  private lastCanonicalText: string | null = null;
  private lastDirty: boolean | null = null;
  private readonly readOnlyCompartment = new Compartment();
  private busy = false;
  private frozen = false;
  private readonly lockedChapters = new Set<string>();
  private readonly bar = new ChapterBar();
  private preview: ChapterPreview | null = null;
  /** Whether the preview covers the editor, whose `mode` stays as it was. */
  private previewing = false;
  private rawProofreading = new Map<CodeMirrorDiagnostic, WysiwygDiagnostic>();
  private changeCount = 0;
  private replacing = false;
  private readonly searchBar: EditorSearchBar;

  constructor(options: EditPanelOptions) {
    this.api = options.api;
    this.fileCache = options.fileCache;
    this.cacheContext = options.cacheContext;
    this.offline = options.offline;
    this.onMessage = options.onMessage;
    this.onWarning = options.onWarning;
    this.onSaved = options.onSaved;
    this.onDirtyChange = options.onDirtyChange;
    this.onChangeCount = options.onChangeCount;
    this.onSelectionActions = options.onSelectionActions;
    this.onSelectionChange = options.onSelectionChange;
    this.onDiagnostic = options.onDiagnostic;
    this.onPovProblem = options.onPovProblem;

    this.element = document.createElement("div");
    this.element.className = "edit-panel";
    this.element.dataset.testid = "edit-panel";

    this.bar.onTab = (tab) => {
      if (tab === "preview") {
        this.showPreview();
      } else if (this.previewing) {
        this.leavePreview(tab);
      } else {
        this.onModeChosen(tab);
      }
    };

    this.rawHost = document.createElement("div");
    this.rawHost.dataset.testid = "edit-raw";
    this.wysiwygHost = document.createElement("div");
    this.wysiwygHost.dataset.testid = "edit-wysiwyg";
    const scroll = document.createElement("div");
    scroll.className = "edit-scroll";
    const sheet = document.createElement("div");
    sheet.className = "edit-sheet";
    sheet.append(this.rawHost, this.wysiwygHost);
    scroll.append(sheet);
    this.searchBar = new EditorSearchBar({
      onSearch: (words) => this.search(words),
      onPrevious: () => this.goToMatch(this.searchSteps().previous),
      onNext: () => this.goToMatch(this.searchSteps().next),
    });
    this.element.append(this.bar.element, scroll, this.formatPopup.element, this.searchBar.element);
    this.element.addEventListener("contextmenu", (event) => {
      // The search box keeps the browser's menu, which pastes into it.
      if (!(event.target instanceof HTMLInputElement)) {
        event.preventDefault();
      }
    });
    this.scroller = scroll;
    scroll.addEventListener("scroll", () => this.formatPopup.close(), { capture: true });
    // A scroll event does not bubble, and the raw view scrolls inside its own element.
    scroll.addEventListener("scroll", () => this.refreshSearchSteps(), { capture: true });
    scroll.addEventListener("scroll", () => this.scheduleRememberView());

    const state = EditorState.create({
      doc: "",
      extensions: [
        lineNumbers(),
        EditorView.lineWrapping,
        unbrokenAttributes,
        history(),
        keymap.of([...defaultKeymap, ...historyKeymap]),
        indentOnInput(),
        syntaxHighlighting(defaultHighlightStyle, { fallback: true }),
        markdown(),
        rawSearchField,
        this.readOnlyCompartment.of(this.editableExtensions()),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) {
            this.notifyDirty();
            this.recordChange();
            this.refreshWordCount();
            this.scheduleCacheWrite();
          }
          if (update.docChanged || update.selectionSet) {
            this.refreshSearchSteps();
            this.onEditActivity?.();
          }
          if (update.selectionSet && !this.replacing) {
            this.scheduleRememberView();
          }
        }),
      ],
    });
    this.view = new EditorView({ state, parent: this.rawHost });
    this.wysiwyg = new WysiwygView({
      onChange: () => {
        this.refreshSearchSteps();
        this.notifyDirty();
        this.recordChange();
        this.onEditActivity?.();
        this.refreshWordCount();
        this.scheduleCacheWrite();
      },
      onSelectionChange: () => {
        this.formatPopup.close();
        this.refreshSearchSteps();
        this.onSelectionChange?.();
        this.onEditActivity?.();
        this.scheduleRememberView();
      },
      onEnterSelection: (context) => {
        this.onSelectionActions?.(context);
      },
      onEnterDiagnostic: (diagnostic) => {
        this.onDiagnostic?.(diagnostic);
      },
    });
    this.wysiwygHost.append(this.wysiwyg.element);
    this.wysiwygHost.addEventListener("contextmenu", (event) => this.openParagraphMenu(event));
    // A right-click would otherwise move the caret into the word under the
    // cursor, which ProseMirror sees as a selection change and uses to close
    // the diagnostic menu the click just opened. Stop the caret move at the
    // source so the menu stays up.
    this.wysiwygHost.addEventListener("mousedown", (event) => {
      if (event.button === 2) {
        event.preventDefault();
      }
    });
    this.rawHost.addEventListener("contextmenu", (event) => this.openRawParagraphMenu(event));
    // The editor reads the browser's final selection after the mouse comes up,
    // so the selection is offered once that has happened.
    this.wysiwygHost.addEventListener("mouseup", (event) => {
      if (event.button === 0) {
        setTimeout(() => this.offerSelectionActions(), 0);
      }
    });
    this.wysiwygHost.addEventListener("keydown", (event) => {
      if (event.shiftKey && SELECTION_KEYS.has(event.key)) {
        clearTimeout(this.shiftSelectionTimer);
        this.shiftSelectionTimer = setTimeout(() => this.offerSelectionActions(), SHIFT_SELECTION_PAUSE_MS);
      }
    });
    this.applyMode();
    this.refreshPreviewAvailability();
  }

  /** Hold *preview* below the bar, to cover the editor while the Preview tab is selected. */
  attachPreview(preview: ChapterPreview): void {
    this.preview = preview;
    preview.element.hidden = true;
    this.bar.addTemplateSelect(preview.templateSelect);
    this.scroller.after(preview.element);
    this.refreshPreviewAvailability();
  }

  isPreviewing(): boolean {
    return this.previewing;
  }

  /** Build the preview again, if it is on show. */
  refreshPreview(): void {
    if (this.previewing && this.chapterId !== null) {
      void this.preview?.open(this.chapterId);
    }
  }

  private showPreview(): void {
    if (this.previewing) {
      return;
    }
    this.rememberView();
    this.setPreviewing(true);
    if (this.element.contains(document.activeElement)) {
      (document.activeElement as HTMLElement).blur();
    }
    this.refreshPreview();
  }

  /** Show the editor again, in *mode* and where it was left; nothing changes when the preview is not on show. */
  private leavePreview(mode: Mode): void {
    if (!this.previewing) {
      return;
    }
    this.setPreviewing(false);
    this.onModeChosen(mode);
    this.restoreView();
  }

  private setPreviewing(previewing: boolean): void {
    this.previewing = previewing;
    this.formatPopup.close();
    this.scroller.hidden = previewing;
    this.searchBar.element.hidden = previewing;
    if (this.preview !== null) {
      this.preview.element.hidden = !previewing;
    }
    this.selectTab();
    if (!previewing) {
      this.preview?.close();
    }
    this.onSelectionChange?.();
  }

  private selectTab(): void {
    this.bar.select(this.previewing ? "preview" : this.mode);
  }

  /** Turn the Preview tab on or off for the open chapter and the connection, leaving a preview that is no longer possible. */
  refreshPreviewAvailability(): void {
    const reason = this.whyNoPreview();
    this.bar.setPreviewUnavailable(reason);
    if (reason !== null) {
      this.leavePreview("wysiwyg");
    }
  }

  private whyNoPreview(): string | null {
    if (this.preview === null || this.chapterId === null || this.lastCanonicalText === null) {
      return "Open a chapter to preview it.";
    }
    if (this.isOffline()) {
      return "Unavailable offline.";
    }
    return frontMatterFields(this.lastCanonicalText).category === "Character"
      ? "Character chapters are not exported, so they have no preview."
      : null;
  }

  private isWysiwygShown(): boolean {
    return this.mode === "wysiwyg" && !this.previewing;
  }

  /** Hand the WYSIWYG selection, if there is one, to the caller to offer its actions. */
  private offerSelectionActions(): void {
    if (!this.isWysiwygShown()) {
      return;
    }
    const context = this.wysiwyg.selectionContext();
    if (context !== null) {
      this.onSelectionActions?.(context);
    }
  }

  /**
   * Show the formatting popup by the WYSIWYG selection with *rows* of buttons,
   * each handed to *run* when chosen.
   */
  openSelectionPopup(rows: ResponseButton[][], run: (button: ResponseButton) => void): void {
    if (!this.isWysiwygShown()) {
      return;
    }
    const edges = this.wysiwyg.selectionEdges();
    const fallback = this.wysiwygHost.getBoundingClientRect();
    const edge = { left: fallback.left, top: fallback.top, bottom: fallback.top };
    this.formatPopup.open(rows, edges?.first ?? edge, edges?.last ?? edge, run);
  }

  closeSelectionPopup(): void {
    this.formatPopup.close();
  }

  /**
   * Right-click: hand selected text to the caller, which offers its actions in
   * the response area, and otherwise the squiggle under the pointer, a
   * proofreading one before a point-of-view one. Selected text comes first so
   * that foreign words, which are all squiggles, can be formatted.
   */
  private openParagraphMenu(event: MouseEvent): void {
    const context = this.wysiwyg.selectionContext();
    if (context !== null) {
      event.preventDefault();
      this.onSelectionActions?.(context);
      return;
    }
    const diagnostic = this.wysiwyg.diagnosticAtPoint(event.clientX, event.clientY);
    if (diagnostic !== null) {
      event.preventDefault();
      this.onDiagnostic?.(diagnostic);
      return;
    }
    const povSentence = this.wysiwyg.povSentenceAt(event.target);
    if (povSentence !== null) {
      event.preventDefault();
      this.onPovProblem?.(povSentence);
    }
  }

  private openRawParagraphMenu(event: MouseEvent): void {
    if (this.mode !== "raw") {
      return;
    }
    const diagnostic = this.rawDiagnosticAtPoint(event.clientX, event.clientY);
    if (diagnostic === null) {
      return;
    }
    event.preventDefault();
    this.onDiagnostic?.(diagnostic);
  }

  private rawDiagnosticAtPoint(x: number, y: number): WysiwygDiagnostic | null {
    const position = this.view.posAtCoords({ x, y });
    if (position === null) {
      return null;
    }
    let hit: { diagnostic: CodeMirrorDiagnostic; from: number; to: number } | null = null;
    forEachDiagnostic(this.view.state, (diagnostic, from, to) => {
      if (hit === null && position >= from && position <= to) {
        hit = { diagnostic, from, to };
      }
    });
    if (hit === null) {
      return null;
    }
    const found = hit as { diagnostic: CodeMirrorDiagnostic; from: number; to: number };
    const meta = this.rawProofreading.get(found.diagnostic);
    if (!meta) {
      return null;
    }
    const word = rawProofreadingText(this.view.state.doc.sliceString(found.from, found.to));
    return { ...meta, from: found.from, to: found.to, word };
  }

  /** The speaker mark at the WYSIWYG caret; the raw view has no marks, so it answers null. */
  speakerAtCaret(): CaretSpeaker | null {
    return this.isWysiwygShown() ? this.wysiwyg.speakerAtCaret() : null;
  }

  /** The notes of the marks at the WYSIWYG caret; the raw view shows no marks. */
  notesAtCaret(): NoteSpec[] {
    return this.isWysiwygShown() ? this.wysiwyg.notesAtCaret() : [];
  }

  /** The WYSIWYG text of the quote with *utteranceId*, joined across its lines. */
  utteranceText(utteranceId: string): string {
    return this.mode === "wysiwyg" ? this.wysiwyg.utteranceText(utteranceId) : "";
  }

  /**
   * The `data-speakers` entry the next save will change for *ordinal* of the
   * paragraph, where a null `entry` is a removal. Null when the buffer and the
   * saved chapter agree.
   */
  unsavedSpeakerEntry(paragraphId: string, ordinal: number): { entry: string | null } | null {
    if (this.mode !== "wysiwyg" || this.lastCanonicalText === null) {
      return null;
    }
    const entry = speakerEntryIn(this.content(), paragraphId, ordinal);
    return entry === speakerEntryIn(this.lastCanonicalText, paragraphId, ordinal) ? null : { entry };
  }

  /** Set or remove one `data-speakers` entry in the WYSIWYG buffer; the next save carries it. */
  setSpeakerEntry(paragraphId: string, ordinal: number, entry: string | null): boolean {
    return this.mode === "wysiwyg" && !this.isLocked() && this.wysiwyg.setSpeakerEntry(paragraphId, ordinal, entry);
  }

  /**
   * Apply a quote action chosen from the response area: set, change, or clear
   * the layout of the named paragraphs. The args come from outside the editor,
   * so the layout and identities are checked before anything changes.
   */
  applyQuote(rawArgs: unknown): boolean {
    if (!this.isWysiwygShown() || typeof rawArgs !== "object" || rawArgs === null) {
      return false;
    }
    const args = rawArgs as Record<string, unknown>;
    const layout = args.layout;
    if (!isParagraphLayout(layout)) {
      return false;
    }
    if (!Array.isArray(args.paragraph_ids) || args.paragraph_ids.length === 0) {
      return false;
    }
    if (!args.paragraph_ids.every((id) => id === null || typeof id === "string")) {
      return false;
    }
    const ids = args.paragraph_ids as Array<string | null>;
    const indexes = Array.isArray(args.paragraph_indexes)
      ? args.paragraph_indexes.map((value) =>
          typeof value === "number" && Number.isInteger(value) ? value : Number.NaN,
        )
      : [];
    return this.wysiwyg.setLayoutByIds(ids, indexes, layout);
  }

  /**
   * Apply a formatting patch, or a toggle, chosen from the response area to
   * the current selection. The patch comes from outside the editor, so its values are
   * checked before anything changes.
   */
  applyFormat(rawArgs: unknown): boolean {
    if (!this.isWysiwygShown() || typeof rawArgs !== "object" || rawArgs === null) {
      return false;
    }
    const toggle = (rawArgs as Record<string, unknown>).toggle;
    if (toggle !== undefined) {
      return isFormatToggle(toggle) && this.wysiwyg.toggleFormat(toggle);
    }
    const changes = (rawArgs as Record<string, unknown>).changes;
    if (typeof changes !== "object" || changes === null) {
      return false;
    }
    const patch: FormatPatch = {};
    for (const [key, value] of Object.entries(changes)) {
      if (typeof value !== "string") {
        return false;
      }
      if (key === "style" && (value === "" || value === "italic" || value === "normal")) {
        patch.style = value;
      } else if (key === "decoration" && (value === "" || value === "underline" || value === "none")) {
        patch.decoration = value;
      } else if (key === "weight" && (value === "" || value === "bold" || value === "normal")) {
        patch.weight = value;
      } else if (key === "family" && (value === "" || value === "monospace" || value === "normal")) {
        patch.family = value;
      } else if (key === "size" && (value === "" || /^\d+(\.\d+)?em$/.test(value))) {
        patch.size = value;
      } else {
        return false;
      }
    }
    return this.wysiwyg.applyFormat(patch);
  }

  getMode(): Mode {
    return this.mode;
  }

  setRawMarkdownEnabled(enabled: boolean): void {
    this.bar.setRawMarkdownEnabled(enabled);
  }

  setMode(mode: Mode): void {
    if (mode === this.mode) {
      return;
    }
    this.formatPopup.close();
    const text = this.isDirty() ? this.content() : (this.lastCanonicalText ?? this.content());
    const place = this.caretPlace();
    const ratio = this.caretRatio();
    this.mode = mode;
    this.applyMode();
    this.replaceDoc(text);
    this.placeCaret(place);
    if (ratio !== null) {
      // The view just shown has no layout until the next frame, so the caret cannot be measured before then.
      requestAnimationFrame(() => {
        if (this.mode === mode) {
          this.scrollCaretTo(ratio);
        }
      });
    }
  }

  private caretPlace(): CaretPlace {
    return this.mode === "raw"
      ? rawCaretPlace(this.view.state.doc.toString(), this.view.state.selection.main.head)
      : this.wysiwyg.caretPlace();
  }

  private placeCaret(place: CaretPlace): void {
    if (this.mode === "wysiwyg") {
      this.wysiwyg.placeCaret(place);
      return;
    }
    const pos = rawPosOfPlace(this.view.state.doc.toString(), place);
    if (pos !== null) {
      this.view.dispatch({ selection: { anchor: pos } });
    }
  }

  /** The scroller of the view on show, and the caret's top on screen in it, or null when it cannot be measured. */
  private caretOnScreen(): { scroller: HTMLElement; caretTop: number } | null {
    const scroller = this.mode === "raw" ? this.view.scrollDOM : this.scroller;
    const caretTop =
      this.mode === "raw" ? screenTopOf(() => this.view.coordsAtPos(this.view.state.selection.main.head)) : this.wysiwyg.caretTop();
    return caretTop === null ? null : { scroller, caretTop };
  }

  /** How far down its view the caret sits, as a share of the view's height; null when it cannot be measured. */
  private caretRatio(): number | null {
    const shown = this.caretOnScreen();
    if (shown === null || shown.scroller.clientHeight === 0) {
      return null;
    }
    return (shown.caretTop - shown.scroller.getBoundingClientRect().top) / shown.scroller.clientHeight;
  }

  private scrollCaretTo(ratio: number): void {
    const shown = this.caretOnScreen();
    if (shown === null) {
      return;
    }
    const { scroller, caretTop } = shown;
    scroller.scrollTop = scrollTopKeepingCaretAt(
      { scrollTop: scroller.scrollTop, viewportTop: scroller.getBoundingClientRect().top, clientHeight: scroller.clientHeight, caretTop },
      ratio,
    );
    this.focus();
  }

  /** Move keyboard focus to the search box; false when no chapter is open to search, or the preview covers it. */
  focusSearch(): boolean {
    if (this.chapterId === null || this.previewing) {
      return false;
    }
    this.searchBar.focus();
    return true;
  }

  /** The open document's character rows, whose names a one-word search recognises. */
  searchCharacters: () => ChapterListRow[] = () => [];

  private search(words: string): boolean {
    this.markSearchWords(words.trim() === "" ? null : (characterQueryFor(words, this.searchCharacters()) ?? words));
    const first = this.searchMatches().at(0) ?? null;
    this.goToMatch(first);
    if (first === null) {
      this.markSearchWords(null);
    }
    return first !== null;
  }

  private markSearchWords(words: SearchQuery | null): void {
    this.view.dispatch({ effects: setRawSearchWords.of(words) });
    this.wysiwyg.highlightSearchWords(words);
    this.refreshSearchSteps();
  }

  private searchMatches(): WordRange[] {
    return this.mode === "raw" ? rawSearchMatches(this.view.state) : this.wysiwyg.searchMatches();
  }

  private searchSteps(): SearchSteps {
    const caret = this.mode === "raw" ? this.view.state.selection.main.head : this.wysiwyg.caret();
    return searchSteps(this.searchMatches(), caret, (match) => this.isMatchOnScreen(match));
  }

  private refreshSearchSteps(): void {
    const { previous, next } = this.searchSteps();
    this.searchBar.setSteps(previous !== null, next !== null);
  }

  private isMatchOnScreen(match: WordRange): boolean {
    if (this.mode === "wysiwyg") {
      return this.wysiwyg.isMatchOnScreen(match, this.scroller);
    }
    if (this.view.scrollDOM.clientHeight === 0) {
      return true;
    }
    const scrollerBox = this.view.scrollDOM.getBoundingClientRect();
    const matchTop = screenTopOf(() => this.view.coordsAtPos(match.from));
    return matchTop !== null && matchTop >= scrollerBox.top && matchTop <= scrollerBox.bottom;
  }

  private goToMatch(match: WordRange | null): void {
    if (match === null) {
      return;
    }
    this.jumpCount += 1;
    if (this.mode === "raw") {
      const scroll = this.isMatchOnScreen(match) ? "nearest" : "center";
      this.view.dispatch({
        selection: { anchor: match.from },
        effects: EditorView.scrollIntoView(match.from, { y: scroll }),
      });
    } else {
      this.wysiwyg.goToMatch(match, this.scroller);
    }
    this.focus();
    this.refreshSearchSteps();
  }

  /** Return keyboard focus to whichever view is showing. */
  focus(): void {
    if (this.previewing) {
      return;
    }
    if (this.mode === "raw") {
      this.view.focus();
    } else {
      this.wysiwyg.focus();
    }
  }

  /**
    * Open a chapter, saving the open buffer first when it is dirty. Opening the
    * chapter already shown does nothing — no save, no re-read — so re-clicking
    * it in the chapter list leaves the buffer exactly as the writer left it.
    *
    * A failed save keeps the editor on the open chapter: the click that would
    * leave it must not lose the writer's text. The failure is already reported
    * by save() to the message panel; the writer can retry the click once the
    * backend answers again.
    */
  async open(chapterId: string): Promise<void> {
    if (chapterId === this.chapterId) {
      return;
    }
    if (this.isDirty()) {
      const saved = await this.save();
      if (saved === null) {
        return;
      }
    }
    if (this.previewing) {
      // The position was recorded when the preview opened; the text has no layout to measure until the next frame.
      this.leavePreview("wysiwyg");
    } else {
      this.rememberView();
    }
    await this.load(chapterId);
    this.restoreView();
    if (this.chapterId === chapterId) {
      this.onOpened(chapterId);
    }
  }

  /** Record where the open chapter is: its selection and scroll position. */
  rememberView(): void {
    if (this.viewTimer !== null) {
      clearTimeout(this.viewTimer);
      this.viewTimer = null;
    }
    // Hidden text has no layout, so its scroll position would be recorded as the top of the chapter.
    if (this.chapterId === null || this.viewStore === null || this.previewing) {
      return;
    }
    this.viewStore.set(this.chapterId, this.captureView());
  }

  private scheduleRememberView(): void {
    if (this.viewStore === null || this.chapterId === null) {
      return;
    }
    if (this.viewTimer !== null) {
      clearTimeout(this.viewTimer);
    }
    this.viewTimer = setTimeout(() => this.rememberView(), REMEMBER_VIEW_DELAY_MS);
  }

  private captureView(): ChapterView {
    if (this.mode === "raw") {
      const text = this.view.state.doc.toString();
      const { anchor, head } = this.view.state.selection.main;
      const scrollDom = this.view.scrollDOM;
      const block = this.view.lineBlockAtHeight(scrollDom.scrollTop);
      return {
        anchor: rawPointAt(text, anchor),
        head: rawPointAt(text, head),
        scroll: { ...withoutOffset(rawPointAt(text, block.from)), pixels: scrollDom.scrollTop - block.top },
        fraction: scrolledFraction(scrollDom),
      };
    }
    const { anchor, head } = this.wysiwyg.selectionPoints();
    return { anchor, head, scroll: this.wysiwyg.topParagraph(this.scroller), fraction: scrolledFraction(this.scroller) };
  }

  /**
   * Put the open chapter back where it was left. The selection goes back at
   * once; the scroll waits a frame, because the new text has no layout yet.
   */
  private restoreView(): void {
    const chapterId = this.chapterId;
    const view = chapterId === null ? null : this.viewStore?.get(chapterId) ?? null;
    if (view === null) {
      return;
    }
    if (this.mode === "raw") {
      const text = this.view.state.doc.toString();
      const anchor = rawPosOf(text, view.anchor);
      const head = rawPosOf(text, view.head);
      if (anchor !== null && head !== null) {
        this.view.dispatch({ selection: { anchor, head } });
      }
    } else {
      this.wysiwyg.restoreSelection(view.anchor, view.head);
    }
    const jumpsBefore = this.jumpCount;
    requestAnimationFrame(() => {
      if (this.chapterId !== chapterId || this.jumpCount !== jumpsBefore) {
        return;
      }
      this.restoreScroll(view);
      this.focus();
    });
  }

  private restoreScroll(view: ChapterView): void {
    if (this.mode === "raw") {
      const scrollDom = this.view.scrollDOM;
      const pos = view.scroll.paragraph_id === null ? null : rawPosOf(this.view.state.doc.toString(), { ...view.scroll, offset: 0 });
      scrollDom.scrollTop =
        pos === null ? fractionTop(scrollDom, view.fraction) : this.view.lineBlockAt(pos).top + view.scroll.pixels;
      return;
    }
    this.scroller.scrollTop = 0;
    const found =
      view.scroll.paragraph_id !== null &&
      this.wysiwyg.scrollToParagraph(this.scroller, view.scroll.paragraph_id, view.scroll.pixels);
    if (!found) {
      this.scroller.scrollTop = fractionTop(this.scroller, view.fraction);
    }
  }

  setContent(text: string): void {
    this.replaceDoc(text);
  }

  /** Add markdown paragraphs after the open chapter's text, leaving them for the writer to save. */
  appendParagraphs(markdown: string): void {
    this.replaceDoc(`${this.content().trimEnd()}\n\n${markdown}\n`);
    this.notifyDirty();
  }

  content(): string {
    return this.mode === "raw" ? this.view.state.doc.toString() : this.wysiwyg.content();
  }

  /** Drop the last chapter's search, and let the next one be made only while a chapter is open. */
  private resetSearch(chapterOpen: boolean): void {
    this.markSearchWords(null);
    this.searchBar.clearMessage();
    this.searchBar.setEnabled(chapterOpen);
  }

  clear(): void {
    this.resetSearch(false);
    this.chapterId = null;
    this.refreshFrozen();
    this.cachePath = null;
    this.lastCanonicalText = null;
    this.replaceDoc("");
    this.updateHeader();
    this.notifyDirty();
    this.resetChangeCount(true);
    this.onSelectionChange?.();
  }

  isDirty(): boolean {
    if (this.lastCanonicalText === null) {
      return false;
    }
    return this.mode === "raw"
      ? this.view.state.doc.toString() !== this.lastCanonicalText
      : this.hasUnsavedFrontMatter() ||
          this.wysiwyg.plainContent() !== chapterBody(this.lastCanonicalText) ||
          this.wysiwyg.layoutSignature() !== layoutSignatureOf(this.lastCanonicalText);
  }

  hasUnsavedFrontMatter(): boolean {
    if (this.lastCanonicalText === null) {
      return false;
    }
    const current = this.mode === "raw" ? frontMatterOf(this.view.state.doc.toString()) : this.wysiwyg.frontMatter();
    return current !== frontMatterOf(this.lastCanonicalText);
  }

  lastCanonical(): string | null {
    return this.lastCanonicalText;
  }

  isCacheDirty(): boolean {
    if (this.fileCache === undefined || this.cachePath === null) {
      return false;
    }
    return this.fileCache.isCacheDirty(this.cachePath, this.content());
  }

  private isOffline(): boolean {
    return this.offline?.() === true;
  }

  private async cachedChapter(chapterId: string): Promise<string | null> {
    if (this.fileCache === undefined) {
      return null;
    }
    const context = this.cacheContext?.(chapterId) ?? null;
    if (context === null) {
      this.cachePath = null;
      return null;
    }
    const path = this.fileCache.chapterPath(context.documentTitle, context.chapter);
    const cached = await this.fileCache.readChapter(path);
    if (cached !== null) {
      this.cachePath = path;
      this.fileCache.recordCacheText(path, cached);
    }
    return cached;
  }

  async flushCache(): Promise<void> {
    await this.fileCache?.flush();
  }

  private scheduleCacheWrite(): void {
    if (this.fileCache !== undefined && this.cachePath !== null) {
      this.fileCache.scheduleWrite(this.cachePath, this.content());
    }
  }

  private async writeCache(text: string): Promise<void> {
    if (this.fileCache === undefined || this.cachePath === null) {
      return;
    }
    await this.fileCache.writeChapter(this.cachePath, text);
  }

  private async syncCacheOnLoad(chapterId: string, backendText: string, replaceCache: boolean): Promise<string> {
    if (this.fileCache === undefined) {
      return backendText;
    }
    const context = this.cacheContext?.(chapterId) ?? null;
    if (context === null) {
      this.cachePath = null;
      return backendText;
    }
    const path = this.fileCache.chapterPath(context.documentTitle, context.chapter);
    this.cachePath = path;
    const cached = await this.fileCache.readChapter(path);
    if (replaceCache || cached === null || cached === backendText) {
      await this.fileCache.writeChapter(path, backendText);
      return backendText;
    }

    this.fileCache.recordCacheText(path, cached);
    const choice = await openModal({
      title: "File cache has changes",
      body: "The cached copy of this chapter differs from the server. Save the cached text to the backend first, or replace it with the server version?",
      buttons: [
        { label: "Overwrite cache", value: "overwrite" },
        { label: "Save to backend", value: "save", primary: true },
      ],
    });
    if (choice === "save") {
      const response = await this.api.saveChapterDocument(chapterId, cached);
      this.onSaved?.(chapterId, response.content);
      await this.fileCache.writeChapter(path, response.content);
      return response.content;
    }
    await this.fileCache.writeChapter(path, backendText);
    return backendText;
  }

  /** The chapter whose document the panel is showing, if any. */
  currentChapter(): string | null {
    return this.chapterId;
  }

  /**
   * Highlight each place the chapter names the character titled *title*, or
   * clear the highlight when it is null. Only the WYSIWYG view keeps the name
   * marks this needs.
   */
  highlightMentionsOf(title: string | null): void {
    if (this.mode === "wysiwyg") {
      this.wysiwyg.highlightMentionsOf(title);
    }
  }

  /**
   * Mark the paragraphs that mention the character titled *title* in every
   * chapter the panel shows, or stop when it is null. The WYSIWYG view keeps
   * the title, so the mark returns when the writer switches back from raw.
   */
  highlightFilteredMentionsOf(title: string | null): void {
    this.wysiwyg.highlightFilteredMentionsOf(title);
  }

  /** Mark the words the character titled *title* speaks in every chapter the panel shows, or stop when it is null. */
  highlightFilteredWords(words: string | null): void {
    this.wysiwyg.highlightFilteredWords(words);
  }

  /** Mark the lines where a voice wavers, by utterance, with the note to show on each; null clears them. */
  markWaveringLines(notes: Map<string, string> | null): void {
    this.wysiwyg.markWaveringLines(notes);
  }

  highlightFilteredSpeechOf(title: string | null): void {
    this.wysiwyg.highlightFilteredSpeechOf(title);
  }

  /**
   * Select one or more sentences of a paragraph as the WYSIWYG view shows it,
   * so a reply's highlight button can point the writer at them. No sentence
   * named selects the whole paragraph. The raw view has no sentences (the
   * canonical file is its content), so there it answers false.
   */
  selectSentences(paragraphId: string, sentenceIndexes: number[] | null): boolean {
    this.leavePreview("wysiwyg");
    this.jumpCount += 1;
    return this.mode === "wysiwyg" && this.wysiwyg.selectSentences(paragraphId, sentenceIndexes);
  }

  /**
   * Put the caret at the start of the paragraph, near the top of the view, and select nothing, so that the next key
   * typed replaces no text. A paragraph that is gone leaves the chapter at its top.
   */
  goToParagraph(paragraphId: string): void {
    this.leavePreview("wysiwyg");
    this.jumpCount += 1;
    const chapterId = this.chapterId;
    const jump = this.jumpCount;
    this.placeCaret({ paragraphId, paragraphIndex: 0, offset: 0 });
    // A chapter just opened has no layout until the next frame, so the caret cannot be measured before then.
    requestAnimationFrame(() => {
      if (this.chapterId === chapterId && this.jumpCount === jump) {
        this.scrollCaretTo(0);
      }
    });
  }

  proofreadingParagraph(): ProofreadingParagraph | null {
    if (this.mode === "raw") {
      const paragraph = rawProofreadingParagraphAt(
        this.view.state.doc.toString(),
        this.view.state.selection.main.head,
      );
      return paragraph?.context ?? null;
    }
    return this.wysiwyg.currentProofreadingParagraph();
  }

  setProofreadingDiagnostics(
    context: ProofreadingParagraph,
    diagnostics: ProofreadingDiagnostic[],
  ): WysiwygDiagnostic[] {
    if (this.mode === "raw") {
      const paragraph = rawProofreadingParagraphFor(this.view.state.doc.toString(), context);
      if (paragraph === null) {
        this.clearRawProofreadingDiagnostics();
        return [];
      }
      const mapped = mapRawProofreadingDiagnostics(paragraph, diagnostics);
      const lintDiagnostics = mapped.map((diagnostic): CodeMirrorDiagnostic => ({
        from: diagnostic.from,
        to: diagnostic.to,
        severity: lintSeverity(diagnostic.severity),
        message: diagnostic.message,
        source: diagnostic.rule_id,
      }));
      this.rawProofreading = new Map(
        lintDiagnostics.map((diagnostic, index) => [diagnostic, mapped[index]]),
      );
      this.view.dispatch(setLintDiagnostics(this.view.state, lintDiagnostics));
      return mapped;
    }
    return this.wysiwyg.setProofreadingDiagnostics(context, diagnostics);
  }

  clearProofreadingDiagnostics(): void {
    this.wysiwyg.clearProofreadingDiagnostics();
    this.clearRawProofreadingDiagnostics();
  }

  applyProofreadingReplacement(diagnostic: WysiwygDiagnostic, replacement: string): boolean {
    if (this.mode === "raw") {
      const length = this.view.state.doc.length;
      if (
        typeof diagnostic.from !== "number" ||
        typeof diagnostic.to !== "number" ||
        diagnostic.from < 0 ||
        diagnostic.to > length ||
        diagnostic.from >= diagnostic.to ||
        rawProofreadingText(this.view.state.doc.sliceString(diagnostic.from, diagnostic.to)) !==
          diagnostic.word
      ) {
        return false;
      }
      this.view.dispatch({
        changes: { from: diagnostic.from, to: diagnostic.to, insert: replacement },
      });
      return true;
    }
    return this.wysiwyg.applyProofreadingReplacement(diagnostic, replacement);
  }

  applyProofreadingPair(diagnostic: WysiwygDiagnostic): boolean {
    if (this.mode === "raw") {
      if (!diagnostic.pair) {
        return false;
      }
      const length = this.view.state.doc.length;
      const edits = [
        { from: diagnostic.from, to: diagnostic.to, insert: diagnostic.pair.replacement },
        {
          from: diagnostic.pair.from,
          to: diagnostic.pair.to,
          insert: diagnostic.pair.partnerReplacement,
        },
      ];
      if (edits.some((edit) => edit.from < 0 || edit.to > length || edit.from >= edit.to)) {
        return false;
      }
      this.view.dispatch({ changes: edits });
      return true;
    }
    return this.wysiwyg.applyProofreadingPair(diagnostic);
  }

  private clearRawProofreadingDiagnostics(): void {
    this.rawProofreading.clear();
    this.view.dispatch(setLintDiagnostics(this.view.state, []));
  }

  paragraphTexts(): string[] {
    return this.wysiwyg.paragraphTexts();
  }

  scenesOpened(): boolean[] {
    return this.wysiwyg.scenesOpened();
  }

  caretParagraph(): { text: string; preceding: string; opensScene: boolean } | null {
    return this.wysiwyg.caretParagraph();
  }

  setWordNotes(notesFor: WordNotesFor): void {
    this.wysiwyg.setWordNotes(notesFor);
    this.onMarksDrawn?.();
  }

  setPovProblems(problemsFor: PovProblemsFor): void {
    this.wysiwyg.setPovProblems(problemsFor);
    this.onMarksDrawn?.();
  }

  getLanguage(): string {
    return this.wysiwyg.getLanguage();
  }

  /** Have CodeMirror measure its lines again, which it needs after their font size changes. */
  remeasureRawText(): void {
    this.view.requestMeasure();
  }

  setLanguage(lang: string): void {
    this.wysiwyg.setLanguage(lang);
    this.onEditActivity?.();
  }

  private notifyDirty(): void {
    const dirty = this.isDirty();
    if (dirty === this.lastDirty) {
      return;
    }
    this.lastDirty = dirty;
    this.onDirtyChange?.(dirty);
  }

  /** The number of edits the open chapter has accumulated since it was last saved. */
  unsavedChangeCount(): number {
    return this.changeCount;
  }

  private recordChange(): void {
    if (this.replacing) {
      return;
    }
    this.changeCount += 1;
    this.onChangeCount?.(this.changeCount);
  }

  private resetChangeCount(notify: boolean): void {
    this.changeCount = 0;
    if (notify) {
      this.onChangeCount?.(0);
    }
  }

  /**
   * The facets that decide whether the raw editor takes input.
   *
   * `EditorState.readOnly` stops user edits changing the document;
   * `EditorView.editable` takes the contenteditable attribute with it, so the
   * panel reads as frozen rather than merely swallowing keys.
   */
  private editableExtensions(): Extension[] {
    return [EditorState.readOnly.of(this.frozen), EditorView.editable.of(!this.frozen)];
  }

  /**
   * Freeze the whole panel while a save or load is in flight or the open
   * chapter is locked, and release it otherwise.
   *
   * The class greys the panel and turns clicks away; the editors' editable
   * facets stop typing; the focus leaves whatever the writer was typing into,
   * so a keystroke held over the change cannot land once the save completes.
   */
  private refreshFrozen(): void {
    const next = this.busy || this.isLocked();
    if (next === this.frozen) {
      return;
    }
    this.frozen = next;
    this.element.classList.toggle("is-busy", next);
    this.view.dispatch({ effects: this.readOnlyCompartment.reconfigure(this.editableExtensions()) });
    this.wysiwyg.setEditable(!next);
    if (next) {
      (document.activeElement as HTMLElement | null)?.blur?.();
    }
  }

  private setBusy(next: boolean): void {
    this.busy = next;
    this.refreshFrozen();
  }

  /** Whether the open chapter is locked by `lockWhile`. */
  isLocked(): boolean {
    return this.chapterId !== null && this.lockedChapters.has(this.chapterId);
  }

  /**
   * Keep *chapterId* read-only while *work* changes it on the server, then show
   * the server's version. Other chapters stay editable. Nothing is read again
   * when another chapter is open by then, or when the buffer holds an unsaved
   * change made from outside the editor, such as a new point of view.
   */
  async lockWhile<Result>(chapterId: string, work: () => Promise<Result>): Promise<Result> {
    this.lockedChapters.add(chapterId);
    this.refreshFrozen();
    try {
      const result = await work();
      if (this.chapterId === chapterId && !this.isDirty() && !this.isOffline()) {
        this.rememberView();
        await this.load(chapterId, { replaceCache: true });
        this.restoreView();
      }
      return result;
    } finally {
      this.lockedChapters.delete(chapterId);
      this.refreshFrozen();
    }
  }

  /** Show *chapterId* from the server. *replaceCache* overwrites a differing cached copy without asking. */
  async load(chapterId: string, { replaceCache = false }: { replaceCache?: boolean } = {}): Promise<void> {
    this.formatPopup.close();
    this.setBusy(true);
    try {
      let content: string;
      const warnings: string[] = [];
      if (this.isOffline()) {
        const cached = await this.cachedChapter(chapterId);
        if (cached === null) {
          this.onMessage?.("Chapter is not available offline.");
          return;
        }
        content = cached;
      } else {
        const response = await this.api.getChapterDocument(chapterId);
        content = await this.syncCacheOnLoad(chapterId, response.content, replaceCache);
        warnings.push(...(response.warnings ?? []));
      }
      if (this.chapterId !== chapterId) {
        this.resetSearch(true);
        this.wysiwyg.clearPovProblems();
      }
      this.chapterId = chapterId;
      this.lastCanonicalText = content;
      this.replaceDoc(content);
      this.notifyDirty();
      this.resetChangeCount(false);
      this.updateHeader();
      this.refreshPreview();
      this.onSelectionChange?.();
      for (const warning of warnings) {
        this.onWarning?.(warning);
      }
    } catch (error) {
      reportError("Load chapter", error, this.onMessage);
    } finally {
      this.setBusy(false);
    }
  }

  /** Save the open chapter; null when it could not be, which *onFailure* hears the reason for. */
  async save(onFailure = this.onMessage): Promise<DocumentContentResponse | null> {
    const chapterId = this.chapterId;
    if (chapterId === null) {
      return null;
    }
    this.setBusy(true);
    try {
      if (this.isOffline()) {
        const text = this.content();
        await this.writeCache(text);
        this.onMessage?.("Saved to the file cache.");
        this.onSaved?.(chapterId, text);
        return { content: text, summary: null, warnings: [] };
      }
      const response = await this.api.saveChapterDocument(chapterId, this.content());
      await this.writeCache(response.content);
      this.rememberView();
      this.lastCanonicalText = response.content;
      this.replaceDoc(response.content);
      this.notifyDirty();
      this.resetChangeCount(true);
      this.updateHeader();
      this.onMessage?.(saveMessage(response));
      this.onSaved?.(chapterId, response.content);
      for (const warning of response.warnings ?? []) {
        this.onWarning?.(warning);
      }
      return response;
    } catch (error) {
      reportError("Save chapter", error, onFailure);
      return null;
    } finally {
      this.setBusy(false);
    }
  }

  private replaceDoc(text: string): void {
    this.wysiwyg.setContent(text);
    this.replacing = true;
    this.view.dispatch({
      changes: { from: 0, to: this.view.state.doc.length, insert: text },
    });
    this.replacing = false;
    this.clearRawProofreadingDiagnostics();
    this.refreshSearchSteps();
    this.onEditActivity?.();
  }

  private applyMode(): void {
    const raw = this.mode === "raw";
    this.rawHost.hidden = !raw;
    this.wysiwygHost.hidden = raw;
    this.selectTab();
    this.element.dataset.mode = this.mode;
  }

  private updateHeader(): void {
    this.bar.showChapter(this.lastCanonicalText, this.currentWordCount());
    this.refreshPreviewAvailability();
  }

  /** The number of words in the open chapter's body, counted in the front end. */
  private currentWordCount(): number {
    const text =
      this.mode === "raw"
        ? chapterBody(this.view.state.doc.toString())
        : this.wysiwyg.plainContent();
    return countWords(text);
  }

  /** Update just the word-count label as the body changes, without rebuilding the header. */
  private refreshWordCount(): void {
    this.bar.setWordCount(this.currentWordCount());
  }

  /**
   * Take the front matter of *savedText*, which the server has just stored for
   * *chapterId*, leaving the chapter's text, saved or not, as it is.
   */
  showSavedFrontMatter(chapterId: string, savedText: string): void {
    if (chapterId !== this.chapterId || this.lastCanonicalText === null) {
      return;
    }
    const context = this.cacheContext?.(chapterId) ?? null;
    if (this.fileCache !== undefined && context !== null) {
      this.cachePath = this.fileCache.chapterPath(context.documentTitle, context.chapter);
    }
    const block = frontMatterOf(savedText);
    this.lastCanonicalText = block + this.lastCanonicalText.slice(frontMatterOf(this.lastCanonicalText).length);
    this.wysiwyg.setFrontMatter(block);
    this.replacing = true;
    this.view.dispatch({
      changes: { from: 0, to: frontMatterOf(this.view.state.doc.toString()).length, insert: block },
      annotations: Transaction.addToHistory.of(false),
    });
    this.replacing = false;
    if (!this.isDirty() && this.cachePath !== null) {
      this.fileCache?.scheduleWrite(this.cachePath, this.lastCanonicalText);
    }
    this.updateHeader();
    this.refreshPreview();
    this.notifyDirty();
  }

  /**
   * Rewrite the buffer's pov line in place after a POV set or clear elsewhere.
   *
   * The open buffer's front matter would otherwise go stale — and its next
   * save, carrying no pov, would clear what the modal just set. The clean
   * baseline learns the new line too, so the save sends it; the live buffer
   * (which may hold unsaved edits) is rewritten in place, not replaced from
   * the baseline, so those edits survive.
   */
  refreshPovLine(povTitle: string | null): void {
    const rewrite = (text: string | null): string | null => {
      if (text === null) {
        return null;
      }
      if (!text.startsWith("---")) {
        return text;
      }
      const lines = text.split("\n");
      const closing = lines.findIndex((line, index) => index > 0 && line.startsWith("---"));
      if (closing === -1) {
        return text;
      }
      const kept = lines.filter((line, index) => index === 0 || index >= closing || !line.startsWith("pov:"));
      if (povTitle) {
        const bodyLines = lines.length - closing;
        kept.splice(kept.length - bodyLines, 0, `pov: ${povTitle}`);
      }
      return kept.join("\n");
    };
    this.lastCanonicalText = rewrite(this.lastCanonicalText);
    this.replaceDoc(rewrite(this.content()) ?? "");
    this.updateHeader();
    this.notifyDirty();
  }
}

function lintSeverity(severity: string): "error" | "warning" | "info" | "hint" {
  if (severity === "error") {
    return "error";
  }
  if (severity === "info") {
    return "info";
  }
  if (severity === "hint") {
    return "hint";
  }
  return "warning";
}

function saveMessage(response: DocumentContentResponse): string {
  const summary = response.summary;
  if (!summary) {
    return "Saved.";
  }
  const parts: string[] = [];
  if (summary.changed > 0) {
    parts.push(`${summary.changed} changed`);
  }
  if (summary.added > 0) {
    parts.push(`${summary.added} added`);
  }
  if (summary.deleted > 0) {
    parts.push(`${summary.deleted} deleted`);
  }
  const detail = parts.length > 0 ? parts.join(", ") : "no changes";
  return `Saved. ${detail}.`;
}
const REMEMBER_VIEW_DELAY_MS = 2000;

/** The keys that, held with Shift, grow or shrink a selection. */
const SELECTION_KEYS: ReadonlySet<string> = new Set([
  "ArrowLeft",
  "ArrowRight",
  "ArrowUp",
  "ArrowDown",
  "Home",
  "End",
  "PageUp",
  "PageDown",
]);

/** How long the writer pauses after a Shift-key selection before the formatting popup opens. */
const SHIFT_SELECTION_PAUSE_MS = 500;

function scrolledFraction(scroller: HTMLElement): number {
  const range = scroller.scrollHeight - scroller.clientHeight;
  return range > 0 ? scroller.scrollTop / range : 0;
}

function fractionTop(scroller: HTMLElement, fraction: number): number {
  return Math.max(0, fraction * (scroller.scrollHeight - scroller.clientHeight));
}

function withoutOffset(point: { paragraph_id: string | null }): { paragraph_id: string | null } {
  return { paragraph_id: point.paragraph_id };
}
