import type { ChapterAttrs, ChapterListField, ChapterListRow } from "../api/types";
import { ChapterFilterBar, type ChapterFilterMethod } from "./chapterFilterBar";
import { ChapterList, orderedForDisplay } from "./chapterList";
import { chapterListValues } from "./chapterText";
import { noSuchCharacter, voiceFilterLines, voiceNotes, waveringChapters } from "./voiceFilter";
import { openContextMenu, type ContextMenuItem } from "./contextMenu";
import { confirmCheckboxModal, confirmModal, povModal, promptModal } from "./modals";
import { MoveMode } from "./moveMode";
import { openChapterAttributesDialog } from "./attributesDialogs";
import { openNewChapterDialog, openNewCharacterDialog } from "./newChapterDialog";
import { reportError } from "../log";
import type { ApiClient } from "../api/client";
import type { CacheChapter, ChapterCacheMove, FileCache } from "../state/fileCache";

export type LeftPanelApi = Pick<
  ApiClient,
  | "listChapters"
  | "createChapter"
  | "updateChapter"
  | "deleteChapter"
  | "reorderChapter"
  | "renumberChapters"
  | "setPov"
  | "matchCharacter"
  | "matchWords"
  | "getVoices"
>;

export interface LeftPanelOptions {
  api: LeftPanelApi;
  offline?: () => boolean;
  fileCache?: FileCache;
  documentTitle?: () => string | null;
  onEdit?: (chapterId: string) => void;
  onMessage?: (text: string) => void;
  onPovChanged?: (chapterId: string, povTitle: string | null) => void;
  onReadonly?: (chapterId: string, title: string) => void;
  /** Export was chosen for a manuscript chapter. */
  onExport?: (chapterId: string) => void;
  /** Chapter attributes was chosen for a chapter. */
  onAttributes?: (chapterId: string, category: "Chapter" | "Character") => void;
  /** Hears the title of the character a Mentions filter matched, or null when no Mentions filter is set. */
  onMentionsFilter?: (title: string | null) => void;
  /** Hears the title of the character a Spoken filter matched, or null when no Spoken filter is set. */
  onSpokenFilter?: (title: string | null) => void;
  /** Hears the words a Word filter searched for, or null when no Word filter is set. */
  onWordFilter?: (words: string | null) => void;
  /** Hears the note on each line where the voice of a Voice filter wavers, by utterance, or null when no Voice filter is set. */
  onVoiceFilter?: (notes: Map<string, string> | null) => void;
  /** Hears what a Voice filter found, or why it found nothing. */
  onVoiceExplained?: (lines: string[]) => void;
  /** Another document is being loaded, or the panel was cleared. */
  onDocumentChanged?: () => void;
  /** Analyse voice was chosen for a character. */
  onAnalyseVoice?: (character: { id: string; title: string }) => void;
  /** Hears a chapter just created by New chapter or New character, to open it. */
  onCreated?: (chapterId: string, category: "Chapter" | "Character") => void;
  /** Hears a chapter the writer has just deleted. */
  onDeleted?: (chapterId: string) => void;
}

export class LeftPanel {
  readonly element: HTMLElement;

  private api: LeftPanelApi;
  private offline?: () => boolean;
  private fileCache?: FileCache;
  private documentTitle?: () => string | null;
  private onEdit?: (chapterId: string) => void;
  private onMessage?: (text: string) => void;
  private onPovChanged?: (chapterId: string, povTitle: string | null) => void;
  private onReadonly?: (chapterId: string, title: string) => void;
  private onExport?: (chapterId: string) => void;
  private onAttributes?: (chapterId: string, category: "Chapter" | "Character") => void;
  private onMentionsFilter?: (title: string | null) => void;
  private onSpokenFilter?: (title: string | null) => void;
  private onWordFilter?: (words: string | null) => void;
  private onVoiceFilter?: (notes: Map<string, string> | null) => void;
  private onVoiceExplained?: (lines: string[]) => void;
  private onAnalyseVoice?: (character: { id: string; title: string }) => void;
  private onCreated?: (chapterId: string, category: "Chapter" | "Character") => void;
  private onDeleted?: (chapterId: string) => void;
  private onDocumentChanged?: () => void;
  private documentId: string | null = null;
  private chapters: ChapterListRow[] = [];
  private chapterList: ChapterList;
  private moveMode: MoveMode | null = null;
  private filterBar: ChapterFilterBar;
  /** Counts filter requests, so an answer that arrives after a newer request, or after a clear, is dropped. */
  private filterRequest = 0;
  private filter: ChapterFilter | null = null;

  constructor(options: LeftPanelOptions) {
    this.api = options.api;
    this.offline = options.offline;
    this.fileCache = options.fileCache;
    this.documentTitle = options.documentTitle;
    this.onEdit = options.onEdit;
    this.onMessage = options.onMessage;
    this.onPovChanged = options.onPovChanged;
    this.onReadonly = options.onReadonly;
    this.onExport = options.onExport;
    this.onAttributes = options.onAttributes;
    this.onMentionsFilter = options.onMentionsFilter;
    this.onSpokenFilter = options.onSpokenFilter;
    this.onWordFilter = options.onWordFilter;
    this.onVoiceFilter = options.onVoiceFilter;
    this.onVoiceExplained = options.onVoiceExplained;
    this.onDocumentChanged = options.onDocumentChanged;
    this.onAnalyseVoice = options.onAnalyseVoice;
    this.onCreated = options.onCreated;
    this.onDeleted = options.onDeleted;
    this.element = document.createElement("div");
    this.element.className = "left-panel";

    this.chapterList = new ChapterList({
      onSelect: (chapterId) => {
        this.select(chapterId);
        this.onEdit?.(chapterId);
      },
      onContext: (chapterId, event) => this.handleContext(chapterId, event),
    });
    this.filterBar = new ChapterFilterBar({
      onFilter: (method, name) => void this.applyFilter(method, name),
    });
    this.element.append(this.filterBar.element, this.chapterList.element);
  }

  /**
   * Load a document's chapters, keeping the selected chapter selected when it
   * is still in the list: reloading the same document after a rename, move,
   * renumber, or POV change must not drop the row the writer is editing, while
   * another document's rows — or a deleted chapter — leave nothing selected.
   */
  async load(documentId: string): Promise<void> {
    try {
      const selectedId = this.chapterList.selectedId();
      if (documentId !== this.documentId) {
        this.clearFilter();
        this.onDocumentChanged?.();
      }
      this.documentId = documentId;
      this.chapters = await this.api.listChapters(documentId);
      this.showChapters();
      this.chapterList.select(selectedId);
    } catch (error) {
      reportError("Load chapters", error, this.onMessage);
    }
  }

  select(chapterId: string | null): void {
    this.chapterList.select(chapterId);
  }

  /**
   * Show the POV and word count of *savedText*, the chapter's text as just saved,
   * beside its title; false when the chapter is not in the loaded document.
   */
  showSavedChapter(chapterId: string, savedText: string): boolean {
    const chapter = this.chapters.find((candidate) => candidate.id === chapterId);
    if (chapter === undefined) {
      return false;
    }
    Object.assign(chapter, chapterListValues(savedText));
    this.chapterList.redrawRow(chapter);
    return true;
  }

  /** The words of the loaded document's chapters, leaving out its Character chapters. */
  manuscriptWordCount(): number {
    return this.manuscriptChapters().reduce((total, chapter) => total + (chapter.word_count ?? 0), 0);
  }

  /** The loaded document's chapters in order, leaving out its Character chapters. */
  manuscriptChapters(): ChapterListRow[] {
    return this.chapters.filter((chapter) => chapter.category !== "Character");
  }

  setChapterListFields(fields: ChapterListField[]): void {
    this.chapterList.setFields(fields);
  }

  /** The loaded document's Character chapters. */
  characters(): ChapterListRow[] {
    return this.chapters.filter((chapter) => chapter.category === "Character");
  }

  currentDocumentId(): string | null {
    return this.documentId;
  }

  selectedChapter(): ChapterListRow | null {
    const chapterId = this.chapterList.selectedId();
    return chapterId === null ? null : this.chapterList.chapter(chapterId) ?? null;
  }

  /** The title of *chapterId*, or null when it is not in the loaded list. */
  titleOf(chapterId: string): string | null {
    return this.chapterList.chapter(chapterId)?.title ?? null;
  }

  async reload(): Promise<void> {
    if (this.documentId !== null) {
      await this.load(this.documentId);
    }
  }

  clear(): void {
    this.documentId = null;
    this.chapters = [];
    this.clearFilter();
    this.chapterList.setChapters([]);
    this.chapterList.select(null);
    this.onDocumentChanged?.();
  }

  /** Set the Word filter to *words*, as if the writer had typed them in the filter bar. */
  filterByWords(words: string): void {
    void this.applyFilter("word", words);
  }

  /** Set the Mentions or Spoken filter to *character*, whose title could also match somebody else. */
  filterByCharacter(method: "mentions" | "spoken", character: { id: string; title: string }): void {
    void this.applyFilter(method, character.title, character);
  }

  /** Set the Voice filter to *character*, and explain it below *introduction*. */
  filterByVoice(character: { id: string; title: string }, introduction: string[]): void {
    void this.applyFilter("voice", character.title, character, introduction);
  }

  /**
   * Filter the list to the manuscript chapters whose POV is, which mention, or in
   * which speaks *known*, or without it the character *name* matches. No method, or a name that matches nobody, clears the
   * filter and blanks the bar. The chapters are fetched again first, because the
   * mention passes update each chapter's mentions in the background after a save.
   */
  private async applyFilter(
    method: ChapterFilterMethod,
    name: string,
    known?: { id: string; title: string },
    introduction: string[] = [],
  ): Promise<void> {
    const request = ++this.filterRequest;
    if (method === "" || this.documentId === null) {
      this.clearFilter();
      this.showChapters();
      return;
    }
    if (this.isOffline()) {
      this.onMessage?.("Unavailable offline.");
      return;
    }
    if (method === "word") {
      await this.applyWordFilter(name);
      return;
    }
    if (method === "voice") {
      await this.applyVoiceFilter(name, known, introduction);
      return;
    }
    try {
      const documentId = this.documentId;
      const [character, chapters] = await Promise.all([
        known ?? this.api.matchCharacter(documentId, name),
        this.api.listChapters(documentId),
      ]);
      if (documentId !== this.documentId || request !== this.filterRequest) {
        return;
      }
      this.chapters = chapters;
      if (character === null) {
        this.clearFilter();
      } else {
        this.filter = { method, characterId: character.id };
        this.filterBar.set(method, character.title);
        this.tellFilter({
          mentions: method === "mentions" ? character.title : null,
          spoken: method === "spoken" ? character.title : null,
        });
      }
      this.showChapters();
    } catch (error) {
      reportError("Filter chapters", error, this.onMessage);
    }
  }

  /** Show only the manuscript chapters the server finds *words* in; blank words clear the filter. */
  private async applyWordFilter(words: string): Promise<void> {
    const documentId = this.documentId;
    if (documentId === null) {
      return;
    }
    const request = this.filterRequest;
    if (!words.trim()) {
      this.clearFilter();
      this.showChapters();
      return;
    }
    try {
      const [chapterIds, chapters] = await Promise.all([
        this.api.matchWords(documentId, words),
        this.api.listChapters(documentId),
      ]);
      if (documentId !== this.documentId || request !== this.filterRequest) {
        return;
      }
      this.chapters = chapters;
      this.filter = { method: "word", chapterIds: new Set(chapterIds) };
      this.filterBar.set("word", words);
      this.tellFilter({ words });
      this.showChapters();
    } catch (error) {
      reportError("Filter chapters", error, this.onMessage);
    }
  }

  /**
   * Show only the chapters with a line where the voice of the character *name* matches wavers, or anybody's when
   * *name* is blank. No chapter is shown for a character whose voice was never analysed.
   */
  private async applyVoiceFilter(
    name: string,
    known: { id: string; title: string } | undefined,
    introduction: string[],
  ): Promise<void> {
    const documentId = this.documentId;
    if (documentId === null) {
      return;
    }
    const request = this.filterRequest;
    const isOvertaken = (): boolean => documentId !== this.documentId || request !== this.filterRequest;
    const typed = name.trim();
    try {
      const character = known ?? (typed === "" ? null : await this.api.matchCharacter(documentId, typed));
      if (isOvertaken()) {
        return;
      }
      if (character === null && typed !== "") {
        this.clearFilter();
        this.showChapters();
        this.onVoiceExplained?.([noSuchCharacter(typed)]);
        return;
      }
      const [voices, chapters] = await Promise.all([
        this.api.getVoices(documentId, character?.id ?? null),
        this.api.listChapters(documentId),
      ]);
      if (isOvertaken()) {
        return;
      }
      this.chapters = chapters;
      this.filter = { method: "voice", chapterIds: waveringChapters(voices) };
      this.filterBar.set("voice", character?.title ?? "");
      this.tellFilter({ voiceNotes: voiceNotes(voices) });
      this.showChapters();
      this.onVoiceExplained?.([...introduction, ...voiceFilterLines(voices, character?.title ?? null, Date.now())]);
    } catch (error) {
      reportError("Filter chapters", error, this.onMessage);
    }
  }

  private clearFilter(): void {
    this.filter = null;
    this.filterBar.clear();
    this.tellFilter({});
  }

  /** Tell each listener what to mark for the filter now set, or null for the filters that are not. */
  private tellFilter(marks: {
    mentions?: string | null;
    spoken?: string | null;
    words?: string;
    voiceNotes?: Map<string, string>;
  }): void {
    this.onMentionsFilter?.(marks.mentions ?? null);
    this.onSpokenFilter?.(marks.spoken ?? null);
    this.onWordFilter?.(marks.words ?? null);
    this.onVoiceFilter?.(marks.voiceNotes ?? null);
  }

  /** Render the loaded chapters, narrowed by the filter when one is set. */
  private showChapters(): void {
    const filter = this.filter;
    const selectedId = this.chapterList.selectedId();
    this.chapterList.setChapters(
      filter === null
        ? this.chapters
        : this.chapters.filter(
            (chapter) => (chapter.category ?? "Chapter") === "Chapter" && matchesFilter(chapter, filter),
          ),
      this.chapters,
    );
    this.chapterList.select(selectedId);
  }

  private isOffline(): boolean {
    return this.offline?.() === true;
  }

  private cacheChapter(chapter: ChapterListRow): CacheChapter {
    return { title: chapter.title, act: chapter.act, category: chapter.category };
  }

  private cacheDocumentTitle(): string | null {
    if (this.fileCache?.isConfigured() !== true) {
      return null;
    }
    return this.documentTitle?.() ?? null;
  }

  private async mirrorMoves(moves: ChapterCacheMove[]): Promise<void> {
    const documentTitle = this.cacheDocumentTitle();
    if (documentTitle !== null && moves.length > 0) {
      await this.fileCache!.moveChapters(documentTitle, moves);
    }
  }

  private async mirrorDeletes(chapters: ChapterListRow[]): Promise<void> {
    const documentTitle = this.cacheDocumentTitle();
    if (documentTitle !== null && chapters.length > 0) {
      await this.fileCache!.deleteChapters(
        documentTitle,
        chapters.map((chapter) => this.cacheChapter(chapter)),
      );
    }
  }

  private handleContext(chapterId: string, event: MouseEvent): void {
    const chapter = this.chapterList.chapter(chapterId);
    if (!chapter) {
      return;
    }
    const offline = this.isOffline();
    const items: ContextMenuItem[] = [
      { label: "Edit", onSelect: () => this.onEdit?.(chapterId) },
      { label: "Read-only view", onSelect: () => this.onReadonly?.(chapterId, chapter.title) },
      { label: "Rename", disabled: offline, onSelect: () => void this.rename(chapterId, chapter.title) },
      {
        label: "Chapter attributes",
        disabled: offline,
        onSelect: () => this.onAttributes?.(chapterId, chapter.category ?? "Chapter"),
      },
    ];
    if (chapter.category === "Character") {
      // A character is neither moved within the manuscript nor numbered.
      items.push(
        { label: "New character", disabled: offline, onSelect: () => void this.newCharacter(chapterId) },
        {
          label: "Analyse voice",
          disabled: offline,
          onSelect: () => this.onAnalyseVoice?.({ id: chapterId, title: chapter.title }),
        },
        {
          label: "Delete",
          disabled: offline,
          onSelect: () => void this.delete(chapterId, chapter.title),
        },
      );
    } else {
      items.push(
        { label: "New chapter", disabled: offline, onSelect: () => void this.newChapter(chapterId) },
        { label: "Move", disabled: offline, onSelect: () => this.startMove(chapterId) },
        { label: "Renumber", disabled: offline, onSelect: () => void this.renumberAll() },
        { label: "POV", disabled: offline, onSelect: () => void this.pov(chapterId) },
        { label: "Export…", disabled: offline, onSelect: () => this.onExport?.(chapterId) },
        {
          label: "Delete",
          disabled: offline,
          onSelect: () => void this.delete(chapterId, chapter.title),
        },
      );
    }
    openContextMenu(event.clientX, event.clientY, items);
  }

  /**
   * Ask for a new chapter's title and add it after *afterChapterId*, or at the
   * end of the manuscript chapters when none is given.
   */
  async newChapter(afterChapterId?: string): Promise<void> {
    if (!this.canCreate()) {
      return;
    }
    const title = await openNewChapterDialog();
    if (title === null) {
      return;
    }
    await this.create({ title, category: "Chapter" }, afterChapterId ?? this.lastOf("Chapter"));
  }

  /**
   * Ask for a new character's details and add it after *afterChapterId*, or at
   * the end of the characters when none is given.
   */
  async newCharacter(afterChapterId?: string): Promise<void> {
    if (!this.canCreate()) {
      return;
    }
    const details = await openNewCharacterDialog();
    if (details === null) {
      return;
    }
    const after = afterChapterId ?? this.lastOf("Character") ?? this.lastOf("Chapter");
    await this.create({ ...details, category: "Character" }, after);
  }

  private canCreate(): boolean {
    if (this.isOffline()) {
      this.onMessage?.("Unavailable offline.");
      return false;
    }
    return this.documentId !== null;
  }

  /** The id of the last chapter of *category*, in list order; null when there is none. */
  private lastOf(category: "Chapter" | "Character"): string | null {
    const ofCategory = this.chapters.filter((chapter) => (chapter.category ?? "Chapter") === category);
    return ofCategory.at(-1)?.id ?? null;
  }

  private async create(
    attrs: Omit<ChapterAttrs, "id"> & { category: "Chapter" | "Character" },
    afterChapterId: string | null,
  ): Promise<void> {
    const documentId = this.documentId;
    if (documentId === null) {
      return;
    }
    const chapterId = crypto.randomUUID();
    try {
      await this.api.createChapter({ id: chapterId, ...attrs }, { document_id: documentId, after_chapter_id: afterChapterId });
    } catch (error) {
      reportError(attrs.category === "Character" ? "New character" : "New chapter", error, this.onMessage);
      return;
    }
    await this.load(documentId);
    this.select(chapterId);
    this.onCreated?.(chapterId, attrs.category);
  }

  /** Ask for a POV character by name until one applies, is cleared, or is cancelled. */
  private async pov(chapterId: string): Promise<void> {
    if (this.isOffline()) {
      this.onMessage?.("Unavailable offline.");
      return;
    }
    if (!this.documentId) {
      return;
    }
    let initial = this.chapterList.chapter(chapterId)?.pov ?? "";
    let warning: string | undefined;
    for (;;) {
      const { value, input } = await povModal({
        title: "POV character",
        label: "Character name",
        initial,
        confirmLabel: "Set POV",
        warning,
      });
      if (value !== "confirm") {
        return;
      }
      const response = await this.api.setPov(chapterId, input);
      if (response.applied) {
        this.onMessage?.(response.pov ? `POV set to "${response.pov.title}".` : "POV cleared.");
        this.onPovChanged?.(chapterId, response.pov?.title ?? null);
        await this.load(this.documentId);
        return;
      }
      initial = response.suggestion ?? input;
      warning = response.warning ?? "No matching character chapter";
    }
  }

  private async rename(chapterId: string, currentTitle: string): Promise<void> {
    if (this.isOffline()) {
      this.onMessage?.("Unavailable offline.");
      return;
    }
    const { value, input } = await promptModal({
      title: "Rename chapter",
      label: "New name",
      initial: currentTitle,
      confirmLabel: "Rename",
    });
    if (value !== "confirm" || !this.documentId) {
      return;
    }
    try {
      await this.retitle(this.documentId, chapterId, input);
    } catch (error) {
      reportError("Rename chapter", error, this.onMessage);
    }
  }

  /** Rename the chapter on the server, in the list and in the file cache. */
  private async retitle(documentId: string, chapterId: string, title: string): Promise<void> {
    const before = this.chapters.find((chapter) => chapter.id === chapterId) ?? null;
    await this.fileCache?.flush();
    await this.api.updateChapter(chapterId, { title });
    await this.load(documentId);
    const after = this.chapters.find((chapter) => chapter.id === chapterId) ?? null;
    if (before !== null && after !== null && before !== after) {
      await this.mirrorMoves([{ id: chapterId, from: this.cacheChapter(before), to: this.cacheChapter(after) }]);
    }
  }

  /**
   * Ask for a manuscript chapter's title and POV until both apply or the
   * writer cancels; true when either changed. The POV goes first, because an
   * unknown name is a likelier slip than a title the server refuses.
   */
  async editAttributes(chapterId: string): Promise<boolean> {
    const documentId = this.documentId;
    if (documentId === null) {
      return false;
    }
    // A POV saved from the raw view's front matter is not in the list until it reloads.
    await this.load(documentId);
    const chapter = this.chapters.find((candidate) => candidate.id === chapterId);
    if (chapter === undefined) {
      return false;
    }
    const saved = { title: chapter.title, pov: chapter.pov ?? "" };
    let current = saved;
    let warning: string | null = null;
    let changed = false;
    for (;;) {
      const entered = await openChapterAttributesDialog(current, warning);
      if (entered === null) {
        return changed;
      }
      current = entered;
      warning = this.titleWarning(chapterId, entered.title);
      if (warning !== null) {
        continue;
      }
      try {
        if (entered.pov !== saved.pov) {
          const response = await this.api.setPov(chapterId, entered.pov);
          if (!response.applied) {
            current = { ...entered, pov: response.suggestion ?? entered.pov };
            warning = response.warning ?? "No matching character chapter";
            continue;
          }
          saved.pov = response.pov?.title ?? "";
          current = { ...entered, pov: saved.pov };
          changed = true;
          await this.load(documentId);
        }
        if (entered.title !== saved.title) {
          await this.retitle(documentId, chapterId, entered.title);
          changed = true;
        }
        return changed;
      } catch (error) {
        warning = reportError("Attributes", error, this.onMessage);
      }
    }
  }

  private titleWarning(chapterId: string, title: string): string | null {
    if (title === "") {
      return "A title is required";
    }
    const used = this.chapters.some(
      (chapter) => chapter.id !== chapterId && chapter.title.toLowerCase() === title.toLowerCase(),
    );
    return used ? `There is already a chapter called "${title}"` : null;
  }

  private async delete(chapterId: string, title: string): Promise<void> {
    if (this.isOffline()) {
      this.onMessage?.("Unavailable offline.");
      return;
    }
    const confirmed = await confirmModal({
      title: "Delete chapter",
      message: `Are you sure you want to delete "${title}"?`,
      confirmLabel: "Delete",
    });
    if (!confirmed || !this.documentId) {
      return;
    }
    const before = this.chapters.find((chapter) => chapter.id === chapterId) ?? null;
    try {
      await this.fileCache?.flush();
      await this.api.deleteChapter(chapterId);
      this.onDeleted?.(chapterId);
      await this.load(this.documentId);
      if (before !== null) {
        await this.mirrorDeletes([before]);
      }
    } catch (error) {
      reportError("Delete chapter", error, this.onMessage);
    }
  }

  private async renumberAll(): Promise<void> {
    if (this.isOffline()) {
      this.onMessage?.("Unavailable offline.");
      return;
    }
    if (!this.documentId) {
      return;
    }
    const { confirmed, checked } = await confirmCheckboxModal({
      title: "Renumber chapters",
      message: "Renumber all chapters in their current order?",
      checkboxLabel: " Start from 0",
      checkboxTestId: "renumber-start-zero",
      confirmLabel: "Renumber",
    });
    if (!confirmed) {
      return;
    }
    const beforeById = new Map(this.chapters.map((chapter) => [chapter.id, chapter]));
    try {
      await this.fileCache?.flush();
      const response = await this.api.renumberChapters(this.documentId, { start: checked ? 0 : 1 });
      const count = response.renames.length;
      this.onMessage?.(
        count === 0 ? "No chapters needed renumbering." : `Renumbered ${count} chapter${count === 1 ? "" : "s"}.`,
      );
      await this.load(this.documentId);
      const moves = response.renames.flatMap((rename) => {
        const before = beforeById.get(rename.id);
        const after = this.chapters.find((chapter) => chapter.id === rename.id);
        if (before === undefined || after === undefined || before === after) {
          return [];
        }
        return [
          {
            id: rename.id,
            from: { ...this.cacheChapter(before), title: rename.old_title },
            to: this.cacheChapter(after),
          },
        ];
      });
      await this.mirrorMoves(moves);
    } catch (error) {
      reportError("Renumber", error, this.onMessage);
    }
  }

  private startMove(chapterId: string): void {
    if (this.isOffline()) {
      this.onMessage?.("Unavailable offline.");
      return;
    }
    this.moveMode?.cancel();
    if (this.filter !== null) {
      this.clearFilter();
      this.showChapters();
    }
    this.moveMode = new MoveMode({
      chapterId,
      chapters: orderedForDisplay(this.chapters),
      listElement: this.chapterList.element,
      onCommit: (afterChapterId) => {
        void this.commitMove(chapterId, afterChapterId);
      },
      onCancel: () => {
        this.moveMode = null;
      },
    });
  }

  private async commitMove(chapterId: string, afterChapterId: string | null): Promise<void> {
    this.moveMode = null;
    if (!this.documentId) {
      return;
    }
    const before = this.chapters.find((chapter) => chapter.id === chapterId) ?? null;
    try {
      await this.fileCache?.flush();
      const response = await this.api.reorderChapter(chapterId, afterChapterId);
      this.onMessage?.(response.status.message);
      await this.load(this.documentId);
      const after = this.chapters.find((chapter) => chapter.id === chapterId) ?? null;
      if (before !== null && after !== null && before !== after) {
        await this.mirrorMoves([
          { id: chapterId, from: this.cacheChapter(before), to: this.cacheChapter(after) },
        ]);
      }
    } catch (error) {
      reportError("Move chapter", error, this.onMessage);
    }
  }
}
type ChapterFilter =
  | { method: Exclude<ChapterFilterMethod, "" | "word" | "voice">; characterId: string }
  | { method: "word" | "voice"; chapterIds: Set<string> };

function matchesFilter(chapter: ChapterListRow, filter: ChapterFilter): boolean {
  switch (filter.method) {
    case "pov":
      return chapter.pov_id === filter.characterId;
    case "mentions":
      return (chapter.mentions ?? []).includes(filter.characterId);
    case "spoken":
      return (chapter.spoken ?? []).includes(filter.characterId);
    case "word":
    case "voice":
      return filter.chapterIds.has(chapter.id);
  }
}
