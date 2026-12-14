import { afterEach, describe, expect, it, vi } from "vitest";

import type { ChapterListRow } from "../src/renderer/api/types";
import { ChapterList, actHeaderLabel, groupByAct } from "../src/renderer/layout/chapterList";

function chapters(
  ...rows: Array<
    [id: string, title: string, act: string, category?: "Chapter" | "Character", pov?: string | null]
  >
): ChapterListRow[] {
  return rows.map(([id, title, act, category, pov], index) => ({
    id,
    title,
    act,
    index,
    category,
    pov,
  }));
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("groupByAct", () => {
  it("groups contiguous chapters in act runs, preserving order", () => {
    const runs = groupByAct(chapters(["a", "A", "I"], ["b", "B", "I"], ["c", "C", "II"]));
    expect(runs.map((r) => r.act)).toEqual(["I", "II"]);
    expect(runs[0].chapters.map((c) => c.id)).toEqual(["a", "b"]);
    expect(runs[1].chapters.map((c) => c.id)).toEqual(["c"]);
  });

  it("re-opens a run when the act changes and comes back", () => {
    const runs = groupByAct(chapters(["a", "A", "I"], ["b", "B", "II"], ["c", "C", "I"]));
    expect(runs.map((r) => r.act)).toEqual(["I", "II", "I"]);
  });

  it("labels an empty act as no act", () => {
    expect(actHeaderLabel("")).toBe("No act");
    expect(actHeaderLabel("Act I")).toBe("Act I");
  });

  it("collects character chapters into a Characters section after the acts", () => {
    const runs = groupByAct(
      chapters(["a", "A", "I", "Chapter"], ["d", "Dramatis", "", "Character"], ["b", "B", "II", "Chapter"]),
    );
    expect(runs.map((run) => run.act)).toEqual(["I", "II", ""]);
    expect(runs[2].category).toBe("Character");
    expect(runs[2].chapters.map((chapter) => chapter.id)).toEqual(["d"]);
    expect(actHeaderLabel("", "Character")).toBe("Characters");
  });
});

describe("ChapterList", () => {
  it("renders a Characters header after the act headers", () => {
    const list = new ChapterList();
    list.setChapters(
      chapters(["a", "A", "I", "Chapter"], ["d", "Dramatis", "", "Character"], ["b", "B", "II", "Chapter"]),
    );
    document.body.append(list.element);

    const headers = Array.from(list.element.querySelectorAll("[data-testid='act-header']"));
    expect(headers.map((header) => header.textContent)).toEqual(["I", "II", "Characters"]);
  });

  it("renders act headers and chapter rows", () => {
    const list = new ChapterList();
    list.setChapters(chapters(["a", "A", "I"], ["b", "B", "I"], ["c", "C", "II"]));
    document.body.append(list.element);

    const headers = Array.from(list.element.querySelectorAll("[data-testid='act-header']"));
    expect(headers.map((h) => h.textContent)).toEqual(["I", "II"]);
    const rows = Array.from(list.element.querySelectorAll("[data-testid='chapter-row']"));
    expect(rows.map((r) => r.textContent)).toEqual(["A", "B", "C"]);
  });

  it("shows the POV in braces by default", () => {
    const list = new ChapterList();
    list.setChapters(chapters(["a", "Fun and games 27", "I", "Chapter", "Jael"]));
    document.body.append(list.element);

    const row = list.element.querySelector<HTMLElement>("[data-testid='chapter-row']")!;
    expect(row.textContent).toBe("Fun and games 27 (Jael)");
    expect(row.querySelector(".chapter-details")?.textContent).toBe("(Jael)");
  });

  it("shows the POV whether or not the title ends in a number", () => {
    const list = new ChapterList();
    list.setChapters(chapters(["a", "Fun and games 28 Karakas", "I", "Chapter", "Jael"]));

    const row = list.element.querySelector<HTMLElement>("[data-testid='chapter-row']")!;
    expect(row.textContent).toBe("Fun and games 28 Karakas (Jael)");
  });

  it("shows no braces when the chapter has no POV", () => {
    const list = new ChapterList();
    list.setChapters(chapters(["a", "Fun and games 27", "I", "Chapter", ""]));

    const row = list.element.querySelector<HTMLElement>("[data-testid='chapter-row']")!;
    expect(row.textContent).toBe("Fun and games 27");
    expect(row.querySelector(".chapter-details")).toBeNull();
  });

  it("shows only the word count when only word count is chosen", () => {
    const list = new ChapterList();
    list.setFields(["word_count"]);
    list.setChapters([{ ...chapters(["a", "Opening 1", "I", "Chapter", "Jael"])[0], word_count: 2314 }]);

    const row = list.element.querySelector<HTMLElement>("[data-testid='chapter-row']")!;
    expect(row.textContent).toBe("Opening 1 (2314)");
  });

  it("separates the POV and the word count with a comma and a space", () => {
    const list = new ChapterList();
    list.setFields(["word_count", "pov"]);
    list.setChapters([{ ...chapters(["a", "Opening 1", "I", "Chapter", "Jael"])[0], word_count: 2314 }]);

    const row = list.element.querySelector<HTMLElement>("[data-testid='chapter-row']")!;
    expect(row.textContent).toBe("Opening 1 (Jael, 2314)");
  });

  it("shows a word count of zero", () => {
    const list = new ChapterList();
    list.setFields(["word_count"]);
    list.setChapters([{ ...chapters(["a", "Opening 1", "I"])[0], word_count: 0 }]);

    expect(list.element.querySelector("[data-testid='chapter-row']")!.textContent).toBe("Opening 1 (0)");
  });

  it("shows character rows' word counts too", () => {
    const list = new ChapterList();
    list.setFields(["pov", "word_count"]);
    list.setChapters([{ ...chapters(["k", "Jael", "", "Character"])[0], word_count: 120 }]);

    expect(list.element.querySelector("[data-testid='chapter-row']")!.textContent).toBe("Jael (120)");
  });

  it("shows no braces when no field is chosen", () => {
    const list = new ChapterList();
    list.setFields([]);
    list.setChapters([{ ...chapters(["a", "Opening 1", "I", "Chapter", "Jael"])[0], word_count: 2314 }]);

    expect(list.element.querySelector("[data-testid='chapter-row']")!.textContent).toBe("Opening 1");
  });

  it("shows the share of the manuscript's words before each chapter as a two-digit percentage", () => {
    const list = new ChapterList();
    list.setFields(["percentage"]);
    list.setChapters([
      { ...chapters(["a", "One 1", "I"])[0], word_count: 50 },
      { ...chapters(["b", "Two 2", "I"])[0], word_count: 450 },
      { ...chapters(["c", "Three 3", "II"])[0], word_count: 500 },
    ]);

    const texts = Array.from(list.element.querySelectorAll("[data-testid='chapter-row']")).map((row) => row.textContent);
    expect(texts).toEqual(["One 1 (00%)", "Two 2 (05%)", "Three 3 (50%)"]);
  });

  it("rounds the percentage down, so no chapter shows 100%", () => {
    const list = new ChapterList();
    list.setFields(["percentage"]);
    list.setChapters([
      { ...chapters(["a", "One 1", "I"])[0], word_count: 999 },
      { ...chapters(["b", "Two 2", "I"])[0], word_count: 1 },
    ]);

    expect(list.element.querySelectorAll("[data-testid='chapter-row']")[1].textContent).toBe("Two 2 (99%)");
  });

  it("leaves character chapters out of the percentage and shows none for them", () => {
    const list = new ChapterList();
    list.setFields(["percentage"]);
    list.setChapters([
      { ...chapters(["a", "One 1", "I"])[0], word_count: 100 },
      { ...chapters(["k", "Jael", "", "Character"])[0], word_count: 5000 },
      { ...chapters(["b", "Two 2", "I"])[0], word_count: 100 },
    ]);

    const texts = Array.from(list.element.querySelectorAll("[data-testid='chapter-row']")).map((row) => row.textContent);
    expect(texts).toEqual(["One 1 (00%)", "Two 2 (50%)", "Jael"]);
  });

  it("shows the percentage after the POV and the word count", () => {
    const list = new ChapterList();
    list.setFields(["percentage", "word_count", "pov"]);
    list.setChapters([
      { ...chapters(["a", "One 1", "I", "Chapter", "Jael"])[0], word_count: 100 },
      { ...chapters(["b", "Two 2", "I", "Chapter", "Tobi"])[0], word_count: 300 },
    ]);

    expect(list.element.querySelectorAll("[data-testid='chapter-row']")[1].textContent).toBe("Two 2 (Tobi, 300, 25%)");
  });

  it("shows 00% for every chapter of a manuscript with no words", () => {
    const list = new ChapterList();
    list.setFields(["percentage"]);
    list.setChapters([chapters(["a", "One 1", "I"])[0], chapters(["b", "Two 2", "I"])[0]]);

    const texts = Array.from(list.element.querySelectorAll("[data-testid='chapter-row']")).map((row) => row.textContent);
    expect(texts).toEqual(["One 1 (00%)", "Two 2 (00%)"]);
  });

  it("measures the percentage against the whole document while a filter shows only some chapters", () => {
    const list = new ChapterList();
    list.setFields(["percentage"]);
    const all = [
      { ...chapters(["a", "One 1", "I"])[0], word_count: 300 },
      { ...chapters(["b", "Two 2", "I"])[0], word_count: 100 },
    ];

    list.setChapters([all[1]], all);

    expect(list.element.querySelector("[data-testid='chapter-row']")!.textContent).toBe("Two 2 (75%)");
  });

  it("updates the later chapters' percentages when a chapter's word count changes", () => {
    const list = new ChapterList();
    list.setFields(["percentage"]);
    const rows = [
      { ...chapters(["a", "One 1", "I"])[0], word_count: 100 },
      { ...chapters(["b", "Two 2", "I"])[0], word_count: 100 },
    ];
    list.setChapters(rows);
    list.select("b");

    rows[0].word_count = 300;
    list.redrawRow(rows[0]);

    expect(list.element.querySelectorAll("[data-testid='chapter-row']")[1].textContent).toBe("Two 2 (75%)");
    expect(list.selectedId()).toBe("b");
  });

  it("re-renders the rows when the fields change, keeping the selection", () => {
    const list = new ChapterList();
    list.setChapters([{ ...chapters(["a", "Opening 1", "I", "Chapter", "Jael"])[0], word_count: 2314 }]);
    list.select("a");

    list.setFields(["word_count"]);

    expect(list.element.querySelector("[data-testid='chapter-row']")!.textContent).toBe("Opening 1 (2314)");
    expect(list.selectedId()).toBe("a");
  });

  it("collapses an act run on header click", () => {
    const list = new ChapterList();
    list.setChapters(chapters(["a", "A", "I"], ["b", "B", "I"]));
    document.body.append(list.element);

    const section = list.element.querySelector<HTMLElement>(".act-run")!;
    expect(section.classList.contains("is-collapsed")).toBe(false);
    list.element.querySelector<HTMLElement>("[data-testid='act-header']")!.click();
    expect(section.classList.contains("is-collapsed")).toBe(true);
  });

  it("reports selection on row click and highlights the row", () => {
    const onSelect = vi.fn();
    const list = new ChapterList({ onSelect });
    list.setChapters(chapters(["a", "A", "I"], ["b", "B", "I"]));
    document.body.append(list.element);

    const rows = list.element.querySelectorAll("[data-testid='chapter-row']");
    (rows[0] as HTMLElement).click();
    expect(onSelect).toHaveBeenCalledWith("a");
    expect(list.element.querySelector("[data-chapter-id='a']")!.classList.contains("is-selected")).toBe(true);
    expect(list.element.querySelector("[data-chapter-id='b']")!.classList.contains("is-selected")).toBe(false);
  });

  it("select() highlights a row without reporting", () => {
    const onSelect = vi.fn();
    const list = new ChapterList({ onSelect });
    list.setChapters(chapters(["a", "A", "I"]));
    document.body.append(list.element);

    list.select("a");
    expect(onSelect).not.toHaveBeenCalled();
    expect(list.element.querySelector("[data-chapter-id='a']")!.classList.contains("is-selected")).toBe(true);
  });

  it("emits the context-menu signal with coordinates on right-click", () => {
    const onContext = vi.fn();
    const list = new ChapterList({ onContext });
    list.setChapters(chapters(["a", "A", "I"]));
    document.body.append(list.element);

    const row = list.element.querySelector("[data-testid='chapter-row']")!;
    const event = new MouseEvent("contextmenu", { bubbles: true, clientX: 12, clientY: 34 });
    row.dispatchEvent(event);

    expect(onContext).toHaveBeenCalledTimes(1);
    expect(onContext).toHaveBeenCalledWith("a", expect.any(MouseEvent));
    expect((onContext.mock.calls[0][1] as MouseEvent).clientX).toBe(12);
  });

  it("setChapters replaces the previous list", () => {
    const list = new ChapterList();
    list.setChapters(chapters(["a", "A", "I"]));
    list.setChapters(chapters(["b", "B", "II"]));
    document.body.append(list.element);

    const rows = list.element.querySelectorAll("[data-testid='chapter-row']");
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toBe("B");
  });
});