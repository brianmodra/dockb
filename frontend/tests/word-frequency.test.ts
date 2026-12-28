import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChapterListRow, WordFrequencyResponse } from "../src/renderer/api/types";
import { LeftPanel, type LeftPanelApi } from "../src/renderer/layout/leftPanel";
import { WordFrequencyDialog } from "../src/renderer/layout/wordFrequencyDialog";

const REPORT: WordFrequencyResponse = {
  names: [
    { name: "Jael", count: 310, character_id: "k", forms: [{ text: "Jael", count: 281 }, { text: "Jael Adams", count: 29 }] },
    { name: "Grimes", count: 48, character_id: null, forms: [{ text: "Grimes", count: 48 }] },
  ],
  phrases: [[{ text: "back", count: 425 }], [{ text: "few minutes", count: 39 }], [{ text: "shook his head", count: 52 }], [], []],
  close_repeats: [{ text: "glance", count: 7 }, { text: "nod", count: 4 }],
  characters: [
    { character_id: "k", title: "Jael", paragraphs: 12, mentioned: 10, speaks: 4 },
    { character_id: "m", title: "Tobi's mum", paragraphs: 6, mentioned: 6, speaks: 0 },
    { character_id: "z", title: "Zed", paragraphs: 0, mentioned: 0, speaks: 0 },
  ],
};

let documentId: string | null;
let online: boolean;
const countWords = vi.fn<(id: string) => Promise<WordFrequencyResponse>>();
const onWords = vi.fn();
const onCharacter = vi.fn();
const onMessage = vi.fn();
let dialog: WordFrequencyDialog;

beforeEach(() => {
  documentId = "d1";
  online = true;
  countWords.mockReset().mockResolvedValue(REPORT);
  onWords.mockReset();
  onCharacter.mockReset();
  onMessage.mockReset();
  dialog = new WordFrequencyDialog({ countWords, documentId: () => documentId, isOnline: () => online, onWords, onCharacter, onMessage });
  document.body.append(dialog.restoreButton);
});

afterEach(() => {
  document.body.replaceChildren();
});

function byId<T extends HTMLElement>(testId: string): T | null {
  return document.querySelector<T>(`[data-testid="${testId}"]`);
}

function entries(): string[] {
  return Array.from(document.querySelectorAll("[data-testid='word-frequency-entry']"), (entry) => entry.textContent ?? "");
}

function tab(label: string): HTMLButtonElement {
  return Array.from(document.querySelectorAll<HTMLButtonElement>("[role='tab']")).find((button) => button.textContent === label)!;
}

function clickEntry(index: number): void {
  document.querySelectorAll<HTMLButtonElement>("[data-testid='word-frequency-entry']")[index].click();
}

function characterButtons(row: number): HTMLButtonElement[] {
  return Array.from(document.querySelectorAll("[data-testid='word-frequency-list'] tr")[row].querySelectorAll("button"));
}

async function settle(): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, 0));
}

async function open(): Promise<void> {
  dialog.open();
  await settle();
}

describe("WordFrequencyDialog", () => {
  it("says it is counting, then shows the names first", async () => {
    dialog.open();
    expect(byId("word-frequency-list")!.textContent).toBe("Counting…");
    await settle();

    expect(countWords).toHaveBeenCalledWith("d1");
    const tabs = Array.from(document.querySelectorAll("[role='tab']"), (button) => button.textContent);
    expect(tabs).toEqual(["Names", "Characters", "1 word", "2 words", "3 words", "4 words", "5 words", "Close together"]);
    expect(tab("Names").getAttribute("aria-selected")).toBe("true");
    expect(byId("word-frequency-list")!.textContent).toContain("Jael310");
    expect(entries()).toEqual(["Jael281", "Jael Adams29", "Grimes48"]);
  });

  it("shows each length of phrase in its own tab, and says when there is none", async () => {
    await open();
    tab("3 words").click();
    expect(entries()).toEqual(["shook his head52"]);
    expect(tab("Names").getAttribute("aria-selected")).toBe("false");
    tab("5 words").click();
    expect(byId("word-frequency-list")!.textContent).toBe("Nothing is used twice.");
  });

  it("shows the words repeated close together, and finds one when it is clicked", async () => {
    await open();
    tab("Close together").click();
    expect(tab("Close together").title).toContain("three paragraphs");
    expect(entries()).toEqual(["glance7", "nod4"]);
    clickEntry(0);
    expect(onWords).toHaveBeenCalledWith("glance");
  });

  it("says when no word is repeated close together", async () => {
    countWords.mockResolvedValue({ ...REPORT, close_repeats: [] });
    await open();
    tab("Close together").click();
    expect(byId("word-frequency-list")!.textContent).toBe("No word is repeated close together.");
  });

  it("shows how many paragraphs every character is in", async () => {
    await open();
    tab("Characters").click();
    const rows = Array.from(document.querySelectorAll("[data-testid='word-frequency-list'] tr"), (row) =>
      Array.from(row.children, (cell) => cell.textContent),
    );
    expect(rows).toEqual([
      ["Character", "Paragraphs", "Mentioned", "Speaks"],
      ["Jael", "12", "10", "4"],
      ["Tobi's mum", "6", "6", "0"],
      ["Zed", "0", "0", "0"],
    ]);
  });

  it.each([
    [0, "mentions"],
    [1, "mentions"],
    [2, "spoken"],
  ])("hides and filters by the character when button %i of a row is clicked", async (index, method) => {
    await open();
    tab("Characters").click();
    characterButtons(1)[index].click();
    expect(byId("modal")).toBeNull();
    expect(onCharacter.mock.calls).toEqual([[method, { id: "k", title: "Jael" }]]);
    dialog.restoreButton.click();
    expect(characterButtons(1)).toHaveLength(3);
  });

  it("does not offer a filter that would find nothing", async () => {
    await open();
    tab("Characters").click();
    expect(characterButtons(2).map((button) => button.disabled)).toEqual([false, false, true]);
    expect(characterButtons(3).map((button) => button.disabled)).toEqual([true, true, true]);
  });

  it("says when the document has no characters", async () => {
    countWords.mockResolvedValue({ ...REPORT, characters: [] });
    await open();
    tab("Characters").click();
    expect(byId("word-frequency-list")!.textContent).toBe("This document has no characters.");
  });

  it("hides and filters by the words when an entry is clicked", async () => {
    await open();
    clickEntry(1);
    expect(byId("modal")).toBeNull();
    expect(onWords).toHaveBeenCalledWith("Jael Adams");
  });

  it("comes back as it was, without counting again, when the button is clicked", async () => {
    expect(dialog.restoreButton.hidden).toBe(true);
    await open();
    tab("3 words").click();
    const list = byId("word-frequency-list")!;
    list.scrollTop = 70;
    clickEntry(0);
    expect(dialog.restoreButton.hidden).toBe(false);
    // A browser forgets an element's scroll position when it leaves the page; jsdom does not.
    list.scrollTop = 0;
    online = false;

    dialog.restoreButton.click();

    expect(entries()).toEqual(["shook his head52"]);
    expect(byId("word-frequency-list")!.scrollTop).toBe(70);
    expect(countWords).toHaveBeenCalledTimes(1);
  });

  it("can be closed and brought back", async () => {
    await open();
    byId("word-frequency-close")!.click();
    expect(byId("modal")).toBeNull();
    dialog.restoreButton.click();
    dialog.restoreButton.click();
    expect(document.querySelectorAll("[data-testid='modal']")).toHaveLength(1);
  });

  it("counts again on request, keeping the tab", async () => {
    await open();
    tab("1 word").click();
    countWords.mockResolvedValue({ ...REPORT, phrases: [[{ text: "eyes", count: 9 }], [], [], [], []] });
    const again = byId<HTMLButtonElement>("word-frequency-again")!;
    again.click();
    expect(again.disabled).toBe(true);
    await settle();
    expect(again.disabled).toBe(false);
    expect(entries()).toEqual(["eyes9"]);
  });

  it("counts again when it is opened from the menu", async () => {
    await open();
    byId("word-frequency-close")!.click();
    await open();
    expect(countWords).toHaveBeenCalledTimes(2);
    expect(document.querySelectorAll("[data-testid='modal']")).toHaveLength(1);
  });

  it("keeps the last count when counting again fails", async () => {
    await open();
    countWords.mockRejectedValue(new Error("down"));
    byId("word-frequency-again")!.click();
    await settle();
    expect(entries()).toHaveLength(3);
    expect(onMessage).toHaveBeenCalled();
    expect(byId<HTMLButtonElement>("word-frequency-again")!.disabled).toBe(false);
  });

  it("goes away when the first count fails", async () => {
    countWords.mockRejectedValue(new Error("down"));
    await open();
    expect(byId("modal")).toBeNull();
    expect(dialog.restoreButton.hidden).toBe(true);
    expect(onMessage).toHaveBeenCalled();
  });

  it("needs a document and the server", () => {
    documentId = null;
    dialog.open();
    expect(onMessage).toHaveBeenLastCalledWith("Open a document first.");
    documentId = "d1";
    online = false;
    dialog.open();
    expect(onMessage).toHaveBeenLastCalledWith("Unavailable offline.");
    expect(byId("modal")).toBeNull();
    expect(countWords).not.toHaveBeenCalled();
  });

  it("forgets the report when the document changes, even one still being counted", async () => {
    dialog.open();
    dialog.forget();
    await settle();
    expect(byId("modal")).toBeNull();
    expect(dialog.restoreButton.hidden).toBe(true);
    await open();
    expect(tab("Names").getAttribute("aria-selected")).toBe("true");
    dialog.forget();
    expect(byId("modal")).toBeNull();
    expect(dialog.restoreButton.hidden).toBe(true);
  });
});

describe("LeftPanel", () => {
  const rows: ChapterListRow[] = [
    { id: "a", title: "One", act: "I", index: 0, category: "Chapter" },
    { id: "b", title: "Two", act: "I", index: 1, category: "Chapter" },
  ];

  it("filters by words it is given, showing them in the filter bar", async () => {
    const api = { listChapters: vi.fn(async () => rows), matchWords: vi.fn(async () => ["b"]) } as unknown as LeftPanelApi;
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");
    panel.filterByWords("shook his head");
    await settle();
    expect(api.matchWords).toHaveBeenCalledWith("d1", "shook his head");
    expect(byId<HTMLInputElement>("chapter-filter-name")!.value).toBe("shook his head");
    expect(byId<HTMLSelectElement>("chapter-filter-method")!.value).toBe("word");
  });

  it.each(["mentions", "spoken"] as const)("filters by the character it is given, without matching the title, for %s", async (method) => {
    const spokenOrMentioned = [{ ...rows[0], mentions: [], spoken: [] }, { ...rows[1], mentions: ["liz"], spoken: ["liz"] }];
    const matchCharacter = vi.fn();
    const api = { listChapters: vi.fn(async () => spokenOrMentioned), matchCharacter } as unknown as LeftPanelApi;
    const onMentionsFilter = vi.fn();
    const onSpokenFilter = vi.fn();
    const panel = new LeftPanel({ api, onMentionsFilter, onSpokenFilter });
    document.body.append(panel.element);
    await panel.load("d1");
    panel.filterByCharacter(method, { id: "liz", title: "Liz" });
    await settle();
    expect(matchCharacter).not.toHaveBeenCalled();
    expect(byId<HTMLInputElement>("chapter-filter-name")!.value).toBe("Liz");
    expect(byId<HTMLSelectElement>("chapter-filter-method")!.value).toBe(method);
    expect(Array.from(document.querySelectorAll<HTMLElement>("[data-testid='chapter-row']"), (row) => row.dataset.chapterId)).toEqual(["b"]);
    expect(onMentionsFilter).toHaveBeenLastCalledWith(method === "mentions" ? "Liz" : null);
    expect(onSpokenFilter).toHaveBeenLastCalledWith(method === "spoken" ? "Liz" : null);
  });

  it("does not filter by a character offline", async () => {
    const api = { listChapters: vi.fn(async () => rows) } as unknown as LeftPanelApi;
    let offline = false;
    const onMessage = vi.fn();
    const panel = new LeftPanel({ api, offline: () => offline, onMessage });
    await panel.load("d1");
    offline = true;
    panel.filterByCharacter("mentions", { id: "liz", title: "Liz" });
    await settle();
    expect(onMessage).toHaveBeenCalledWith("Unavailable offline.");
    expect(api.listChapters).toHaveBeenCalledTimes(1);
  });

  it("reports another document and a cleared panel, but not a reload", async () => {
    const onDocumentChanged = vi.fn();
    const panel = new LeftPanel({ api: { listChapters: vi.fn(async () => rows) } as unknown as LeftPanelApi, onDocumentChanged });
    await panel.load("d1");
    await panel.reload();
    expect(onDocumentChanged).toHaveBeenCalledTimes(1);
    await panel.load("d2");
    panel.clear();
    expect(onDocumentChanged).toHaveBeenCalledTimes(3);
  });
});
