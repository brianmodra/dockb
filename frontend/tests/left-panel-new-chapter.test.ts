import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChapterListRow, MutationResponse } from "../src/renderer/api/types";
import { LeftPanel, type LeftPanelApi } from "../src/renderer/layout/leftPanel";
import { openNewChapterDialog, openNewCharacterDialog } from "../src/renderer/layout/newChapterDialog";

vi.mock("../src/renderer/layout/newChapterDialog", () => ({
  openNewChapterDialog: vi.fn(),
  openNewCharacterDialog: vi.fn(),
}));

const ok: MutationResponse = { status: { code: "ok", message: "ok" } };

const ROWS: ChapterListRow[] = [
  { id: "a", title: "A", act: "I", index: 0, category: "Chapter" },
  { id: "b", title: "B", act: "II", index: 1, category: "Chapter" },
  { id: "x", title: "Mary", act: "", index: 2, category: "Character" },
  { id: "y", title: "John", act: "", index: 3, category: "Character" },
];

function fakeApi(rows: ChapterListRow[] = ROWS): LeftPanelApi {
  return {
    listChapters: vi.fn(async () => rows),
    createChapter: vi.fn(async () => ok),
    updateChapter: vi.fn(async () => ok),
    deleteChapter: vi.fn(async () => ok),
    reorderChapter: vi.fn(async () => ok),
    renumberChapters: vi.fn(async () => ({ status: { code: "ok", message: "ok" }, renames: [] })),
    setPov: vi.fn(async () => ({ applied: true, pov: null, warning: null })),
    matchCharacter: vi.fn(async () => null),
  };
}

function row(id: string): HTMLElement {
  return document.querySelector<HTMLElement>(`[data-testid='chapter-row'][data-chapter-id='${id}']`)!;
}

function contextLabels(): string[] {
  return Array.from(document.querySelectorAll("[data-testid='context-menu'] .context-item")).map(
    (item) => item.textContent ?? "",
  );
}

function clickContextItem(label: string): void {
  const item = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item")).find(
    (candidate) => candidate.textContent === label,
  )!;
  item.dispatchEvent(new MouseEvent("click", { bubbles: true }));
}

async function settle(): Promise<void> {
  for (let tick = 0; tick < 5; tick += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

const CHARACTER = {
  title: "Tobi Smith",
  first_name: "Tobi",
  surname: "Smith",
  age: 32,
  location: "Leeds",
  gender: "male" as const,
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(openNewChapterDialog).mockResolvedValue("The Storm");
  vi.mocked(openNewCharacterDialog).mockResolvedValue(CHARACTER);
  vi.spyOn(crypto, "randomUUID").mockReturnValue("00000000-0000-4000-8000-000000000001");
});

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

async function loadedPanel(api: LeftPanelApi, onCreated = vi.fn(), offline = false): Promise<LeftPanel> {
  const panel = new LeftPanel({ api, onCreated, offline: () => offline });
  document.body.append(panel.element);
  await panel.load("d1");
  return panel;
}

describe("New chapter and New character", () => {
  it("offers New chapter on a manuscript chapter's menu and not New character", async () => {
    await loadedPanel(fakeApi());
    row("a").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true }));
    expect(contextLabels()).toContain("New chapter");
    expect(contextLabels()).not.toContain("New character");
  });

  it("offers New character on a character's menu and not New chapter", async () => {
    await loadedPanel(fakeApi());
    row("x").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true }));
    expect(contextLabels()).toContain("New character");
    expect(contextLabels()).not.toContain("New chapter");
  });

  it("adds a new chapter after the right-clicked chapter and opens it", async () => {
    const api = fakeApi();
    const onCreated = vi.fn();
    await loadedPanel(api, onCreated);
    row("a").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true }));
    clickContextItem("New chapter");
    await settle();
    expect(api.createChapter).toHaveBeenCalledWith(
      { id: "00000000-0000-4000-8000-000000000001", title: "The Storm", category: "Chapter" },
      { document_id: "d1", after_chapter_id: "a" },
    );
    expect(onCreated).toHaveBeenCalledWith("00000000-0000-4000-8000-000000000001", "Chapter");
  });

  it("adds a new character after the right-clicked character, with its details", async () => {
    const api = fakeApi();
    const onCreated = vi.fn();
    await loadedPanel(api, onCreated);
    row("x").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true }));
    clickContextItem("New character");
    await settle();
    expect(api.createChapter).toHaveBeenCalledWith(
      {
        id: "00000000-0000-4000-8000-000000000001",
        category: "Character",
        ...CHARACTER,
      },
      { document_id: "d1", after_chapter_id: "x" },
    );
    expect(onCreated).toHaveBeenCalledWith("00000000-0000-4000-8000-000000000001", "Character");
  });

  it("adds a File-menu chapter after the last manuscript chapter", async () => {
    const api = fakeApi();
    const panel = await loadedPanel(api);
    await panel.newChapter();
    expect(vi.mocked(api.createChapter).mock.calls[0][1]).toEqual({ document_id: "d1", after_chapter_id: "b" });
  });

  it("adds a File-menu character after the last character", async () => {
    const api = fakeApi();
    const panel = await loadedPanel(api);
    await panel.newCharacter();
    expect(vi.mocked(api.createChapter).mock.calls[0][1]).toEqual({ document_id: "d1", after_chapter_id: "y" });
  });

  it("adds the first character after the last manuscript chapter", async () => {
    const api = fakeApi(ROWS.slice(0, 2));
    const panel = await loadedPanel(api);
    await panel.newCharacter();
    expect(vi.mocked(api.createChapter).mock.calls[0][1]).toEqual({ document_id: "d1", after_chapter_id: "b" });
  });

  it("adds the first chapter of an empty document first", async () => {
    const api = fakeApi([]);
    const panel = await loadedPanel(api);
    await panel.newChapter();
    expect(vi.mocked(api.createChapter).mock.calls[0][1]).toEqual({ document_id: "d1", after_chapter_id: null });
  });

  it("adds the first manuscript chapter first, ahead of the characters", async () => {
    const api = fakeApi(ROWS.slice(2));
    const panel = await loadedPanel(api);
    await panel.newChapter();
    expect(vi.mocked(api.createChapter).mock.calls[0][1]).toEqual({ document_id: "d1", after_chapter_id: null });
  });

  it("reloads the list and selects the new chapter", async () => {
    const api = fakeApi();
    const panel = await loadedPanel(api);
    const created: ChapterListRow = { id: "00000000-0000-4000-8000-000000000001", title: "The Storm", act: "II", index: 2, category: "Chapter" };
    vi.mocked(api.listChapters).mockResolvedValue([...ROWS.slice(0, 2), created, ...ROWS.slice(2)]);
    await panel.newChapter();
    expect(panel.selectedChapter()?.id).toBe(created.id);
  });

  it("creates nothing when the dialog is cancelled", async () => {
    vi.mocked(openNewChapterDialog).mockResolvedValue(null);
    const api = fakeApi();
    const onCreated = vi.fn();
    const panel = await loadedPanel(api, onCreated);
    await panel.newChapter();
    expect(api.createChapter).not.toHaveBeenCalled();
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("reports a refused create and opens nothing", async () => {
    const api = fakeApi();
    vi.mocked(api.createChapter).mockRejectedValue(new Error("chapter_title_conflict: The Storm"));
    const onCreated = vi.fn();
    const onMessage = vi.fn();
    const panel = new LeftPanel({ api, onCreated, onMessage });
    document.body.append(panel.element);
    await panel.load("d1");
    await panel.newChapter();
    expect(onCreated).not.toHaveBeenCalled();
    expect(onMessage).toHaveBeenCalled();
  });

  it("tells its listener which chapter was deleted", async () => {
    vi.spyOn(await import("../src/renderer/layout/modals"), "confirmModal").mockResolvedValue(true);
    const api = fakeApi();
    const onDeleted = vi.fn();
    const panel = new LeftPanel({ api, onDeleted });
    document.body.append(panel.element);
    await panel.load("d1");
    row("a").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true }));
    clickContextItem("Delete");
    await settle();
    expect(onDeleted).toHaveBeenCalledWith("a");
  });

  it("is unavailable offline", async () => {
    const api = fakeApi();
    const panel = await loadedPanel(api, vi.fn(), true);
    await panel.newChapter();
    expect(openNewChapterDialog).not.toHaveBeenCalled();
    expect(api.createChapter).not.toHaveBeenCalled();
  });
});
