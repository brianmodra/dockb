/**
 * Where each chapter was left: its selection and scroll position, kept per
 * user in this browser's localStorage. The rules are specified in
 * `README_markdown_editor_ui.md` under "Remembered position".
 */

/** A place in a chapter's text: a character offset into a paragraph, named by its id (null when it has none yet). */
export interface TextPoint {
  paragraph_id: string | null;
  offset: number;
}

export interface ChapterView {
  /** Where the selection started; equal to `head` when there is only a cursor. */
  anchor: TextPoint;
  head: TextPoint;
  /** The paragraph at the top of the view and how many pixels of it are scrolled past. */
  scroll: { paragraph_id: string | null; pixels: number };
  /** How far through the chapter the view was scrolled, from 0 to 1, for when the paragraph is gone. */
  fraction: number;
}

interface StoredView extends ChapterView {
  updated_at: number;
}

export interface ChapterViewStoreOptions {
  storage?: Pick<Storage, "getItem" | "setItem">;
  user: string;
  limit?: number;
  now?: () => number;
}

const DEFAULT_LIMIT = 500;

export class ChapterViewStore {
  private readonly storage: Pick<Storage, "getItem" | "setItem">;
  private readonly key: string;
  private readonly limit: number;
  private readonly now: () => number;

  constructor(options: ChapterViewStoreOptions) {
    const storage = options.storage ?? (typeof window === "undefined" ? undefined : window.localStorage);
    this.storage = storage ?? { getItem: () => null, setItem: () => {} };
    this.key = `dockb.chapterViews.${options.user}`;
    this.limit = options.limit ?? DEFAULT_LIMIT;
    this.now = options.now ?? Date.now;
  }

  get(chapterId: string): ChapterView | null {
    const stored = this.read()[chapterId];
    if (!stored) {
      return null;
    }
    const { anchor, head, scroll, fraction } = stored;
    return { anchor, head, scroll, fraction };
  }

  set(chapterId: string, view: ChapterView): void {
    const views = this.read();
    views[chapterId] = { ...view, updated_at: this.now() };
    const newestFirst = Object.entries(views).sort(([, a], [, b]) => b.updated_at - a.updated_at);
    this.write(Object.fromEntries(newestFirst.slice(0, this.limit)));
  }

  remove(chapterId: string): void {
    const views = this.read();
    delete views[chapterId];
    this.write(views);
  }

  private read(): Record<string, StoredView> {
    try {
      const parsed: unknown = JSON.parse(this.storage.getItem(this.key) ?? "{}");
      return parsed !== null && typeof parsed === "object" ? (parsed as Record<string, StoredView>) : {};
    } catch {
      return {};
    }
  }

  private write(views: Record<string, StoredView>): void {
    this.storage.setItem(this.key, JSON.stringify(views));
  }
}
