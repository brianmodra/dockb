import type { ChapterListField, ChapterListRow } from "../api/types";

export interface ActRun {
  act: string;
  chapters: ChapterListRow[];
  category?: "Chapter" | "Character";
}

export interface ChapterListOptions {
  onSelect?: (chapterId: string) => void;
  onContext?: (chapterId: string, event: MouseEvent) => void;
}

export class ChapterList {
  readonly element: HTMLElement;

  private rows: ChapterListRow[] = [];
  private fields: ChapterListField[] = DEFAULT_CHAPTER_LIST_FIELDS;
  private readonly onSelect?: (chapterId: string) => void;
  private readonly onContext?: (chapterId: string, event: MouseEvent) => void;

  constructor(options: ChapterListOptions = {}) {
    this.element = document.createElement("div");
    this.element.dataset.testid = "chapter-list";
    this.element.className = "chapter-list";
    this.onSelect = options.onSelect;
    this.onContext = options.onContext;
  }

  /** Choose what follows each title in parentheses, and re-render the rows with it. */
  setFields(fields: ChapterListField[]): void {
    this.fields = fields;
    const selectedId = this.selectedId();
    this.setChapters(this.rows);
    this.select(selectedId);
  }

  setChapters(chapters: ChapterListRow[]): void {
    this.rows = chapters;
    this.element.replaceChildren(
      ...groupByAct(chapters).map((run) => this.renderRun(run)),
    );
  }

  /** Change *chapter*'s row in place, leaving the selection and the collapsed acts alone. */
  redrawRow(chapter: ChapterListRow): void {
    for (const row of this.element.querySelectorAll<HTMLElement>(".chapter-row")) {
      if (row.dataset.chapterId === chapter.id) {
        this.fillRow(row, chapter);
      }
    }
  }

  select(chapterId: string | null): void {
    this.setSelection(chapterId);
  }

  chapter(chapterId: string): ChapterListRow | undefined {
    return this.rows.find((row) => row.id === chapterId);
  }

  selectedId(): string | null {
    return (
      this.element.querySelector<HTMLElement>(".chapter-row.is-selected")?.dataset.chapterId ??
      null
    );
  }

  private renderRun(run: ActRun): HTMLElement {
    const section = document.createElement("div");
    section.className = "act-run";
    section.dataset.act = run.act;

    const header = document.createElement("button");
    header.type = "button";
    header.className = "act-header";
    header.dataset.testid = "act-header";
    header.textContent = actHeaderLabel(run.act, run.category);
    if (run.category) {
      section.dataset.category = run.category;
    }

    const body = document.createElement("div");
    body.className = "act-body";
    for (const chapter of run.chapters) {
      body.append(this.renderRow(chapter));
    }

    header.addEventListener("click", () => {
      const collapsed = section.classList.toggle("is-collapsed");
      header.setAttribute("aria-expanded", String(!collapsed));
    });

    section.append(header, body);
    return section;
  }

  private renderRow(chapter: ChapterListRow): HTMLElement {
    const row = document.createElement("div");
    row.className = "chapter-row";
    row.dataset.testid = "chapter-row";
    row.dataset.chapterId = chapter.id;
    this.fillRow(row, chapter);

    row.addEventListener("click", () => {
      this.select(chapter.id);
      this.onSelect?.(chapter.id);
    });
    row.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      this.select(chapter.id);
      this.onContext?.(chapter.id, event);
    });

    return row;
  }

  private fillRow(row: HTMLElement, chapter: ChapterListRow): void {
    row.textContent = chapter.title;
    const details = chapterDetails(chapter, this.fields);
    if (details.length > 0) {
      const label = document.createElement("span");
      label.className = "chapter-details";
      label.textContent = `(${details.join(", ")})`;
      row.append(document.createTextNode(" "), label);
    }
  }

  private setSelection(chapterId: string | null): void {
    for (const row of this.element.querySelectorAll(".chapter-row")) {
      row.classList.toggle("is-selected", row.getAttribute("data-chapter-id") === chapterId);
    }
  }
}

export const DEFAULT_CHAPTER_LIST_FIELDS: ChapterListField[] = ["pov"];

/** The values shown after a chapter's title, always POV first, then word count. */
function chapterDetails(chapter: ChapterListRow, fields: ChapterListField[]): string[] {
  const details: string[] = [];
  const pov = chapter.pov?.trim();
  if (fields.includes("pov") && pov) {
    details.push(pov);
  }
  if (fields.includes("word_count") && chapter.word_count !== undefined) {
    details.push(String(chapter.word_count));
  }
  return details;
}

function rowCategory(chapter: ChapterListRow): "Chapter" | "Character" {
  return chapter.category === "Character" ? "Character" : "Chapter";
}

export function groupByAct(chapters: ChapterListRow[]): ActRun[] {
  const manuscript = chapters.filter((chapter) => rowCategory(chapter) === "Chapter");
  const characters = chapters.filter((chapter) => rowCategory(chapter) === "Character");
  const runs: ActRun[] = [];
  for (const chapter of manuscript) {
    const last = runs.at(-1);
    if (last && last.act === chapter.act) {
      last.chapters.push(chapter);
    } else {
      runs.push({ act: chapter.act, chapters: [chapter], category: "Chapter" });
    }
  }
  if (characters.length > 0) {
    runs.push({ act: "", chapters: characters, category: "Character" });
  }
  return runs;
}

export function orderedForDisplay(chapters: ChapterListRow[]): ChapterListRow[] {
  return groupByAct(chapters).flatMap((run) => run.chapters);
}

export function actHeaderLabel(act: string, category?: string): string {
  if (category === "Character") {
    return "Characters";
  }
  return act.trim().length > 0 ? act : "No act";
}