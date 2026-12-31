import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChapterListRow, MutationResponse } from "../src/renderer/api/types";
import { LeftPanel, type LeftPanelApi } from "../src/renderer/layout/leftPanel";
import type { FileCache } from "../src/renderer/state/fileCache";

function fakeApi(overrides: Partial<LeftPanelApi> = {}): LeftPanelApi {
  const ok: MutationResponse = { status: { code: "ok", message: "ok" } };
  return {
    listChapters: vi.fn(async (): Promise<ChapterListRow[]> => []),
    updateChapter: vi.fn(async () => ok),
    deleteChapter: vi.fn(async () => ok),
    reorderChapter: vi.fn(async () => ok),
    renumberChapters: vi.fn(async () => ({ status: { code: "ok", message: "ok" }, renames: [] })),
    setPov: vi.fn(async () => ({ applied: true, pov: null, warning: null })),
    matchCharacter: vi.fn(async () => null),
    ...overrides,
  };
}

function chapters(...rows: Array<[id: string, title: string, act: string]>): ChapterListRow[] {
  return rows.map(([id, title, act], index) => ({ id, title, act, index }));
}

function fakeFileCache(): FileCache {
  return {
    isConfigured: vi.fn(() => true),
    flush: vi.fn(async () => undefined),
    moveChapters: vi.fn(async () => undefined),
    deleteChapters: vi.fn(async () => undefined),
  } as unknown as FileCache;
}

function listRows(): HTMLElement[] {
  return Array.from(document.querySelectorAll("[data-testid='chapter-row']")) as HTMLElement[];
}

function clickContextItem(label: string): void {
  const item = Array.from(
    document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
  ).find((candidate) => candidate.textContent === label)!;
  item.dispatchEvent(new MouseEvent("click", { bubbles: true }));
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("LeftPanel", () => {
  it("shows the chosen chapter list fields after each title", async () => {
    const api = fakeApi({
      listChapters: vi.fn(async () => [
        { id: "a", title: "Opening 1", act: "I", index: 0, pov: "Jael", word_count: 2314 },
      ]),
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    panel.setChapterListFields(["pov", "word_count"]);

    expect(listRows()[0].textContent).toBe("Opening 1 (Jael, 2314)");
  });

  describe("after a chapter is saved", () => {
    const savedText = (frontMatter: string, body: string): string =>
      `---\n${frontMatter}\n---\n\n<span data-par-id="p1">\n${body}\n</span>\n`;

    async function panelWithTwoChapters(): Promise<{ panel: LeftPanel; api: LeftPanelApi }> {
      const api = fakeApi({
        listChapters: vi.fn(async (): Promise<ChapterListRow[]> => [
          { id: "a", title: "Opening 1", act: "I", index: 0, pov: "Jael", pov_id: "j", word_count: 2314 },
          { id: "b", title: "Opening 2", act: "I", index: 1, pov: "Jael", pov_id: "j", word_count: 99 },
        ]),
        matchCharacter: vi.fn(async () => ({ id: "j", title: "Jael" })),
      });
      const panel = new LeftPanel({ api });
      document.body.append(panel.element);
      await panel.load("d1");
      panel.setChapterListFields(["pov", "word_count"]);
      return { panel, api };
    }

    it("shows the saved text's POV and word count, without asking the server", async () => {
      const { panel, api } = await panelWithTwoChapters();

      panel.showSavedChapter("a", savedText("title: Opening 1\npov: Karakas", 'One <span speaker="Jael" utterance="u1">two three</span>.'));

      expect(listRows().map((row) => row.textContent)).toEqual(["Opening 1 (Karakas, 3)", "Opening 2 (Jael, 99)"]);
      expect(api.listChapters).toHaveBeenCalledTimes(1);
    });

    it("drops a POV the saved front matter no longer has", async () => {
      const { panel } = await panelWithTwoChapters();

      panel.showSavedChapter("a", savedText("title: Opening 1", "One two."));

      expect(listRows()[0].textContent).toBe("Opening 1 (2)");
    });

    it("keeps the new values when the rows are drawn again", async () => {
      const { panel } = await panelWithTwoChapters();

      panel.showSavedChapter("a", savedText("pov: Karakas", "One two."));
      panel.setChapterListFields(["word_count"]);

      expect(listRows()[0].textContent).toBe("Opening 1 (2)");
    });

    it("keeps the selected row and the collapsed acts", async () => {
      const { panel } = await panelWithTwoChapters();
      panel.select("a");
      document.querySelector<HTMLElement>("[data-testid='act-header']")!.click();

      panel.showSavedChapter("a", savedText("pov: Karakas", "One two."));

      expect(panel.selectedChapter()?.id).toBe("a");
      expect(document.querySelector(".act-run")!.classList.contains("is-collapsed")).toBe(true);
    });

    it("keeps a chapter in a POV filter's list until the filter is applied again", async () => {
      const { panel } = await panelWithTwoChapters();
      const pulldown = panel.element.querySelector("select")!;
      pulldown.value = "pov";
      pulldown.dispatchEvent(new Event("change"));
      const name = panel.element.querySelector("input")!;
      name.value = "jael";
      name.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      await vi.waitFor(() => expect(panel.element.querySelector("input")!.value).toBe("Jael"));

      panel.showSavedChapter("a", savedText("pov: Karakas", "One two."));

      expect(listRows().map((row) => row.textContent)).toEqual(["Opening 1 (Karakas, 2)", "Opening 2 (Jael, 99)"]);
    });

    it("updates a chapter the filter hides, for when the filter is cleared", async () => {
      const { panel, api } = await panelWithTwoChapters();
      api.matchWords = vi.fn(async () => ["b"]);
      panel.filterByWords("word");
      await vi.waitFor(() => expect(listRows()).toHaveLength(1));

      panel.showSavedChapter("a", savedText("pov: Karakas", "One two."));
      panel.filterByWords("");

      expect(listRows()[0].textContent).toBe("Opening 1 (Karakas, 2)");
    });

    it("totals the words of the manuscript chapters, hidden by a filter or not, but not the characters", async () => {
      const api = fakeApi({
        listChapters: vi.fn(async (): Promise<ChapterListRow[]> => [
          { id: "a", title: "Opening 1", act: "I", index: 0, category: "Chapter", word_count: 2314 },
          { id: "b", title: "Opening 2", act: "I", index: 1, word_count: 99 },
          { id: "c", title: "Uncounted", act: "I", index: 2 },
          { id: "j", title: "Jael", act: "", index: 3, category: "Character", word_count: 5000 },
        ]),
        matchWords: vi.fn(async () => ["b"]),
      });
      const panel = new LeftPanel({ api });
      document.body.append(panel.element);
      await panel.load("d1");
      panel.filterByWords("word");
      await vi.waitFor(() => expect(listRows()).toHaveLength(1));
      expect(panel.manuscriptWordCount()).toBe(2413);

      expect(panel.showSavedChapter("a", savedText("title: Opening 1", "One two."))).toBe(true);

      expect(panel.manuscriptWordCount()).toBe(101);
    });

    it("ignores a chapter that is not in the list", async () => {
      const { panel } = await panelWithTwoChapters();

      expect(panel.showSavedChapter("zzz", savedText("pov: Karakas", "One two."))).toBe(false);

      expect(listRows().map((row) => row.textContent)).toEqual(["Opening 1 (Jael, 2314)", "Opening 2 (Jael, 99)"]);
    });
  });

  it("loads and renders chapters grouped by act", async () => {
    const api = fakeApi({
      listChapters: vi.fn(
        async (): Promise<ChapterListRow[]> =>
          chapters(["a", "A", "I"], ["b", "B", "I"], ["c", "C", "II"]),
      ),
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);

    await panel.load("d1");

    expect(api.listChapters).toHaveBeenCalledWith("d1");
    const headers = Array.from(document.querySelectorAll("[data-testid='act-header']"));
    expect(headers.map((h) => h.textContent)).toEqual(["I", "II"]);
  });

  it("routes load failures into the message panel", async () => {
    const onMessage = vi.fn();
    const api = fakeApi({
      listChapters: vi.fn(async () => {
        throw new Error("backend down");
      }),
    });
    const panel = new LeftPanel({ api, onMessage });
    document.body.append(panel.element);

    await panel.load("d1");
    expect(onMessage).toHaveBeenCalledWith(expect.stringContaining("backend down"));
  });

  it("opens the document editor on chapter row click", async () => {
    const onEdit = vi.fn();
    const panel = new LeftPanel({
      api: fakeApi({
        listChapters: vi.fn(
          async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"]),
        ),
      }),
      onEdit,
    });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(onEdit).toHaveBeenCalledWith("a");
  });

  it("only highlights when right-clicking a chapter, without opening the editor", async () => {
    const onEdit = vi.fn();
    const panel = new LeftPanel({
      api: fakeApi({
        listChapters: vi.fn(
          async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"]),
        ),
      }),
      onEdit,
    });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    expect(document.querySelector("[data-testid='context-menu']")).not.toBeNull();
    expect(onEdit).not.toHaveBeenCalled();
  });

  it("disables backend-changing chapter actions while offline", async () => {
    const api = fakeApi({
      listChapters: vi.fn(
        async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"]),
      ),
    });
    const panel = new LeftPanel({ api, offline: () => true });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const items = Array.from(
      document.querySelectorAll<HTMLButtonElement>("[data-testid='context-menu'] .context-item"),
    );
    const byLabel = new Map(items.map((item) => [item.textContent ?? "", item]));

    expect(byLabel.get("Edit")?.disabled).toBe(false);
    expect(byLabel.get("Read-only view")?.disabled).toBe(false);
    for (const label of ["Rename", "Chapter attributes", "Move", "Renumber", "POV", "Delete"]) {
      expect(byLabel.get(label)?.disabled).toBe(true);
      byLabel.get(label)!.click();
    }
    expect(api.updateChapter).not.toHaveBeenCalled();
    expect(api.deleteChapter).not.toHaveBeenCalled();
    expect(api.reorderChapter).not.toHaveBeenCalled();
    expect(api.renumberChapters).not.toHaveBeenCalled();
    expect(api.setPov).not.toHaveBeenCalled();
  });

  it("opens the document editor on Edit", async () => {
    const onEdit = vi.fn();
    const panel = new LeftPanel({
      api: fakeApi({
        listChapters: vi.fn(
          async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"]),
        ),
      }),
      onEdit,
    });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const menu = document.querySelector("[data-testid='context-menu']");
    expect(menu).not.toBeNull();

    const editItem = Array.from(menu!.querySelectorAll<HTMLElement>(".context-item")).find(
      (n) => n.textContent === "Edit",
    )!;
    editItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(onEdit).toHaveBeenCalledWith("a");
  });

  it("reports Read-only view with the chapter id and title", async () => {
    const onReadonly = vi.fn();
    const panel = new LeftPanel({
      api: fakeApi({
        listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      }),
      onReadonly,
    });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const menu = document.querySelector("[data-testid='context-menu']");
    const item = Array.from(menu!.querySelectorAll<HTMLElement>(".context-item")).find(
      (n) => n.textContent === "Read-only view",
    )!;
    item.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(onReadonly).toHaveBeenCalledWith("a", "A");
  });

  it("renames a chapter through the modal and reloads the list", async () => {
    const updateChapter = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const api = fakeApi({
      listChapters: vi
        .fn(async () => chapters(["a", "A", "I"]))
        .mockResolvedValueOnce(chapters(["a", "A", "I"]))
        .mockResolvedValueOnce(chapters(["a", "Renamed", "I"])),
      updateChapter,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const renameItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Rename")!;
    renameItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));

    const input = document.querySelector<HTMLInputElement>("[data-testid='modal-input']")!;
    expect(input.value).toBe("A");
    input.value = "Renamed";
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );

    await vi.waitFor(() => expect(updateChapter).toHaveBeenCalledWith("a", { title: "Renamed" }));
    await vi.waitFor(() =>
      expect(document.querySelector("[data-testid='chapter-row']")?.textContent).toBe("Renamed"),
    );
  });

  it("deletes a chapter only after confirmation", async () => {
    const deleteChapter = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const api = fakeApi({
      listChapters: vi
        .fn(async () => [chapters(["a", "A", "I"])])
        .mockResolvedValueOnce(chapters(["a", "A", "I"]))
        .mockResolvedValueOnce([]),
      deleteChapter,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const deleteItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Delete")!;
    deleteItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));

    const confirm = document.querySelector("[data-testid='modal']");
    expect(confirm).not.toBeNull();
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[0].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );
    await vi.waitFor(() => expect(deleteChapter).not.toHaveBeenCalled());

    deleteItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );
    await vi.waitFor(() => expect(deleteChapter).toHaveBeenCalledWith("a"));
  });

  it("enters move mode from the menu and commits the reorder", async () => {
    const reorderChapter = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const api = fakeApi({
      listChapters: vi.fn(
        async (): Promise<ChapterListRow[]> =>
          chapters(["a", "A", "I"], ["b", "B", "I"], ["c", "C", "II"]),
      ),
      reorderChapter,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    const rows = listRows();
    // geometry: a@0-20, b@20-40, c@40-60
    rows.forEach((row, i) => {
      const top = i * 20;
      const bottom = top + 20;
      row.getBoundingClientRect = () =>
        ({ top, bottom, left: 0, right: 100, width: 100, height: 20 }) as DOMRect;
    });
    document.body.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: 5, clientY: 5 }));
    rows[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 5, clientY: 5 }));
    const moveItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Move")!;
    moveItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));

    const bar = document.querySelector("[data-testid='move-bar']");
    expect(bar).not.toBeNull();

    document.body.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: 50, clientY: 35 }));
    document.body.querySelector<HTMLElement>("[data-testid='chapter-list']")!.dispatchEvent(
      new MouseEvent("click", { bubbles: true, clientX: 50, clientY: 35 }),
    );
    await vi.waitFor(() => expect(reorderChapter).toHaveBeenCalledWith("a", "b"));
  });

  it("escapes move mode with Esc and makes no API call", async () => {
    const reorderChapter = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const api = fakeApi({
      listChapters: vi.fn(
        async (): Promise<ChapterListRow[]> =>
          chapters(["a", "A", "I"], ["b", "B", "I"], ["c", "C", "II"]),
      ),
      reorderChapter,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    const rows = listRows();
    rows.forEach((row, i) => {
      const top = i * 20;
      row.getBoundingClientRect = () => ({ top, bottom: top + 20 } as DOMRect);
    });
    rows[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 5, clientY: 5 }));
    const moveItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Move")!;
    moveItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));

    window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    expect(document.querySelector("[data-testid='move-bar']")).toBeNull();
    expect(reorderChapter).not.toHaveBeenCalled();
  });

  it("offers Move, Renumber, and POV on a manuscript chapter", async () => {
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const labels = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item")).map(
      (n) => n.textContent,
    );
    expect(labels).toEqual(["Edit", "Read-only view", "Rename", "Chapter attributes", "New chapter", "Move", "Renumber", "POV", "Export…", "Delete"]);
  });

  it("drops Move, Renumber, and POV on a character chapter", async () => {
    const api = fakeApi({
      listChapters: vi.fn(
        async (): Promise<ChapterListRow[]> => [{ id: "k", title: "Karakas", act: "", index: 0, category: "Character" }],
      ),
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const labels = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item")).map(
      (n) => n.textContent,
    );
    expect(labels).toEqual(["Edit", "Read-only view", "Rename", "Chapter attributes", "New character", "Analyse voice", "Delete"]);
  });

  it("sets the POV from the modal and closes it", async () => {
    const setPov = vi.fn(async () => ({ applied: true, pov: { id: "k1", title: "Karakas" }, warning: null }));
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      setPov,
    });
    const onMessage = vi.fn();
    const panel = new LeftPanel({ api, onMessage });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"))
      .find((n) => n.textContent === "POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));

    const input = document.querySelector<HTMLInputElement>("[data-testid='pov-input']")!;
    expect(input).not.toBeNull();
    input.value = "Kiral";
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"))
      .find((n) => n.textContent === "Set POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));

    await vi.waitFor(() => expect(setPov).toHaveBeenCalledWith("a", "Kiral"));
    await vi.waitFor(() => expect(onMessage).toHaveBeenCalledWith('POV set to "Karakas".'));
    await vi.waitFor(() => expect(document.querySelector("[data-testid='pov-input']")).toBeNull());
  });

  it("stays in the POV modal on a suggestion, with the text replaced and the warning shown", async () => {
    const setPov = vi
      .fn(async () => ({ applied: false, pov: null, warning: 'The pov "Kira" did not match; perhaps you meant "Karakas"', suggestion: "Karakas" }))
      .mockResolvedValueOnce({ applied: false, pov: null, warning: 'The pov "Kira" did not match; perhaps you meant "Karakas"', suggestion: "Karakas" })
      .mockResolvedValueOnce({ applied: true, pov: { id: "k1", title: "Karakas" }, warning: null });
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      setPov,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"))
      .find((n) => n.textContent === "POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    document.querySelector<HTMLInputElement>("[data-testid='pov-input']")!.value = "Kira";
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"))
      .find((n) => n.textContent === "Set POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));

    await vi.waitFor(() => {
      const modalInput = document.querySelector<HTMLInputElement>("[data-testid='pov-input']");
      expect(modalInput).not.toBeNull();
      expect(modalInput!.value).toBe("Karakas");
      expect(document.querySelector("[data-testid='pov-warning']")!.textContent).toContain("perhaps you meant");
    });

    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"))
      .find((n) => n.textContent === "Set POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await vi.waitFor(() => expect(setPov).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(document.querySelector("[data-testid='pov-input']")).toBeNull());
  });

  it("pre-fills the POV modal with the chapter's existing POV character", async () => {
    const setPov = vi.fn(async () => ({ applied: true, pov: null, warning: null }));
    const api = fakeApi({
      listChapters: vi.fn(
        async (): Promise<ChapterListRow[]> => [{ id: "a", title: "Opening 1", act: "I", index: 0, pov: "Karakas" }],
      ),
      setPov,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"))
      .find((n) => n.textContent === "POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));

    expect(document.querySelector<HTMLInputElement>("[data-testid='pov-input']")!.value).toBe("Karakas");
  });

  it("tells the shell when a chapter's POV was set", async () => {
    const setPov = vi.fn(async () => ({ applied: true, pov: { id: "k1", title: "Karakas" }, warning: null }));
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      setPov,
    });
    const onPovChanged = vi.fn();
    const panel = new LeftPanel({ api, onPovChanged });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"))
      .find((n) => n.textContent === "POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    document.querySelector<HTMLInputElement>("[data-testid='pov-input']")!.value = "Karakas";
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"))
      .find((n) => n.textContent === "Set POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));

    await vi.waitFor(() => expect(onPovChanged).toHaveBeenCalledWith("a", "Karakas"));
  });

  it("renumbers the document from the context menu after confirming", async () => {
    const renumberChapters = vi.fn(async () => ({
      status: { code: "ok", message: "ok" },
      renames: [
        { id: "a", old_title: "Opening 2", new_title: "Opening 1" },
        { id: "b", old_title: "Setup 5b", new_title: "Setup 2" },
      ],
    }));
    const api = fakeApi({
      listChapters: vi
        .fn(async (): Promise<ChapterListRow[]> => chapters(["a", "Opening 1", "I"], ["b", "Setup 2", "I"]))
        .mockResolvedValueOnce(chapters(["a", "Opening 2", "I"], ["b", "Setup 5b", "I"]))
        .mockResolvedValueOnce(chapters(["a", "Opening 1", "I"], ["b", "Setup 2", "I"])),
      renumberChapters,
    });
    const onMessage = vi.fn();
    const panel = new LeftPanel({ api, onMessage });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const renumberItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Renumber")!;
    renumberItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));

    const confirm = document.querySelector("[data-testid='modal']");
    expect(confirm).not.toBeNull();
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );

    await vi.waitFor(() => expect(renumberChapters).toHaveBeenCalledWith("d1", { start: 1 }));
    await vi.waitFor(() => expect(onMessage).toHaveBeenCalledWith("Renumbered 2 chapters."));
    await vi.waitFor(() =>
      expect(
        Array.from(listRows()).map((row) => row.textContent),
      ).toEqual(["Opening 1", "Setup 2"]),
    );
  });

  it("renumbers from zero when the dialog's box is ticked", async () => {
    const renumberChapters = vi.fn(async () => ({
      status: { code: "ok", message: "ok" },
      renames: [],
    }));
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      renumberChapters,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const renumberItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Renumber")!;
    renumberItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));

    const checkbox = document.querySelector<HTMLInputElement>("[data-testid='renumber-start-zero']");
    expect(checkbox).not.toBeNull();
    checkbox!.checked = true;
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );

    await vi.waitFor(() => expect(renumberChapters).toHaveBeenCalledWith("d1", { start: 0 }));
  });

  it("renumbers nothing without a confirmation", async () => {
    const renumberChapters = vi.fn(async () => ({
      status: { code: "ok", message: "ok" },
      renames: [],
    }));
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      renumberChapters,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const renumberItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Renumber")!;
    renumberItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));

    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[0].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );
    await vi.waitFor(() => expect(renumberChapters).not.toHaveBeenCalled());
  });

  it("says so when nothing needed renumbering", async () => {
    const renumberChapters = vi.fn(async () => ({
      status: { code: "ok", message: "ok" },
      renames: [],
    }));
    const onMessage = vi.fn();
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      renumberChapters,
    });
    const panel = new LeftPanel({ api, onMessage });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const renumberItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Renumber")!;
    renumberItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );

    await vi.waitFor(() => expect(onMessage).toHaveBeenCalledWith("No chapters needed renumbering."));
  });

  it("routes a renumber failure into the message panel", async () => {
    const onMessage = vi.fn();
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      renumberChapters: vi.fn(async () => {
        throw new Error("chapter_title_conflict");
      }),
    });
    const panel = new LeftPanel({ api, onMessage });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    const renumberItem = Array.from(
      document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"),
    ).find((n) => n.textContent === "Renumber")!;
    renumberItem.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].dispatchEvent(
      new MouseEvent("click", { bubbles: true }),
    );

    await vi.waitFor(() => expect(onMessage).toHaveBeenCalledWith(expect.stringContaining("chapter_title_conflict")));
  });

  it("exposes the loaded document id and clears it with the list", async () => {
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");
    expect(panel.currentDocumentId()).toBe("d1");
    expect(listRows()).toHaveLength(1);

    panel.clear();

    expect(panel.currentDocumentId()).toBeNull();
    expect(listRows()).toHaveLength(0);
  });

  it("reports the selected chapter and reloads the list from the backend", async () => {
    const listChapters = vi
      .fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"]))
      .mockResolvedValueOnce(chapters(["a", "A", "I"]))
      .mockResolvedValueOnce(chapters(["a", "Second", "I"]));
    const api = fakeApi({ listChapters });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(panel.selectedChapter()).toEqual({ id: "a", title: "A", act: "I", index: 0 });

    await panel.reload();
    expect(api.listChapters).toHaveBeenLastCalledWith("d1");
    expect(panel.selectedChapter()?.title).toBe("Second");
  });

  it("keeps the selected chapter when a POV change reloads the list", async () => {
    const afterPov = chapters(["a", "A", "I"], ["b", "B2", "I"], ["c", "C", "II"]).map((row) =>
      row.id === "b" ? { ...row, pov: "Karakas" } : row,
    );
    const api = fakeApi({
      listChapters: vi
        .fn(async (): Promise<ChapterListRow[]> => afterPov)
        .mockResolvedValueOnce(chapters(["a", "A", "I"], ["b", "B", "I"], ["c", "C", "II"]))
        .mockResolvedValueOnce(afterPov),
      setPov: vi.fn(async () => ({ applied: true, pov: { id: "k1", title: "Karakas" }, warning: null })),
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[1].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"))
      .find((n) => n.textContent === "POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    document.querySelector<HTMLInputElement>("[data-testid='pov-input']")!.value = "Karakas";
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"))
      .find((n) => n.textContent === "Set POV")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));

    await vi.waitFor(() => expect(listRows()[1].textContent).toBe("B2 (Karakas)"));
    const selected = document.querySelector<HTMLElement>(".chapter-row.is-selected");
    expect(selected?.dataset.chapterId).toBe("b");
  });

  it("keeps the selection on the renamed chapter when the list reloads", async () => {
    const updateChapter = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const api = fakeApi({
      listChapters: vi
        .fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"], ["b", "Renamed", "I"]))
        .mockResolvedValueOnce(chapters(["a", "A", "I"], ["b", "B", "I"]))
        .mockResolvedValueOnce(chapters(["a", "A", "I"], ["b", "Renamed", "I"])),
      updateChapter,
    });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[1].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='context-menu'] .context-item"))
      .find((n) => n.textContent === "Rename")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    document.querySelector<HTMLInputElement>("[data-testid='modal-input']")!.value = "Renamed";
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"))
      .find((n) => n.textContent === "Rename")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true }));

    await vi.waitFor(() => expect(listRows()[1].textContent).toBe("Renamed"));
    const selected = document.querySelector<HTMLElement>(".chapter-row.is-selected");
    expect(selected?.dataset.chapterId).toBe("b");
    expect(selected?.textContent).toBe("Renamed");
  });

  it("drops the selection when the selected chapter is gone from the reloaded list", async () => {
    const listChapters = vi
      .fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"]))
      .mockResolvedValueOnce(chapters(["a", "A", "I"], ["b", "B", "I"]))
      .mockResolvedValueOnce(chapters(["a", "A", "I"]));
    const api = fakeApi({ listChapters });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(panel.selectedChapter()?.id).toBe("b");

    await panel.reload();

    expect(panel.selectedChapter()).toBeNull();
  });

  it("clears the selection when another document is loaded", async () => {
    const listChapters = vi
      .fn(async (): Promise<ChapterListRow[]> => chapters(["z", "Z", "I"]))
      .mockResolvedValueOnce(chapters(["a", "A", "I"]))
      .mockResolvedValueOnce(chapters(["z", "Z", "I"]));
    const api = fakeApi({ listChapters });
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(panel.selectedChapter()?.id).toBe("a");

    await panel.load("d2");

    expect(panel.selectedChapter()).toBeNull();
    expect(document.querySelector(".chapter-row.is-selected")).toBeNull();
  });

  it("mirrors a renamed chapter in the file cache", async () => {
    const cache = fakeFileCache();
    const api = fakeApi({
      listChapters: vi
        .fn(async (): Promise<ChapterListRow[]> => chapters(["a", "Renamed", "I"]))
        .mockResolvedValueOnce(chapters(["a", "A", "I"]))
        .mockResolvedValueOnce(chapters(["a", "Renamed", "I"])),
    });
    const panel = new LeftPanel({ api, fileCache: cache, documentTitle: () => "Novel" });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    clickContextItem("Rename");
    const input = document.querySelector<HTMLInputElement>("[data-testid='modal-input']")!;
    input.value = "Renamed";
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();

    await vi.waitFor(() =>
      expect(cache.moveChapters).toHaveBeenCalledWith("Novel", [
        {
          id: "a",
          from: { title: "A", act: "I", category: undefined },
          to: { title: "Renamed", act: "I", category: undefined },
        },
      ]),
    );
    expect(cache.flush).toHaveBeenCalled();
  });

  it("mirrors a deleted chapter in the file cache", async () => {
    const cache = fakeFileCache();
    const api = fakeApi({
      listChapters: vi
        .fn(async (): Promise<ChapterListRow[]> => [])
        .mockResolvedValueOnce(chapters(["a", "A", "I"]))
        .mockResolvedValueOnce([]),
    });
    const panel = new LeftPanel({ api, fileCache: cache, documentTitle: () => "Novel" });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    clickContextItem("Delete");
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();

    await vi.waitFor(() =>
      expect(cache.deleteChapters).toHaveBeenCalledWith("Novel", [
        { title: "A", act: "I", category: undefined },
      ]),
    );
    expect(cache.flush).toHaveBeenCalled();
  });

  it("mirrors a chapter move that adopts another act", async () => {
    const cache = fakeFileCache();
    const api = fakeApi({
      listChapters: vi
        .fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "II"], ["b", "B", "II"]))
        .mockResolvedValueOnce(chapters(["a", "A", "I"], ["b", "B", "II"]))
        .mockResolvedValueOnce(chapters(["a", "A", "II"], ["b", "B", "II"])),
    });
    const panel = new LeftPanel({ api, fileCache: cache, documentTitle: () => "Novel" });
    document.body.append(panel.element);
    await panel.load("d1");

    const rows = listRows();
    rows.forEach((row, index) => {
      const top = index * 20;
      row.getBoundingClientRect = () =>
        ({ top, bottom: top + 20, left: 0, right: 100, width: 100, height: 20 }) as DOMRect;
    });
    document.body.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: 5, clientY: 5 }));
    rows[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 5, clientY: 5 }));
    clickContextItem("Move");
    document.body.dispatchEvent(new MouseEvent("mousemove", { bubbles: true, clientX: 50, clientY: 35 }));
    document.querySelector<HTMLElement>("[data-testid='chapter-list']")!.dispatchEvent(
      new MouseEvent("click", { bubbles: true, clientX: 50, clientY: 35 }),
    );

    await vi.waitFor(() =>
      expect(cache.moveChapters).toHaveBeenCalledWith("Novel", [
        {
          id: "a",
          from: { title: "A", act: "I", category: undefined },
          to: { title: "A", act: "II", category: undefined },
        },
      ]),
    );
    expect(cache.flush).toHaveBeenCalled();
  });

  it("does not mirror a rename when the backend refuses it", async () => {
    const cache = fakeFileCache();
    const onMessage = vi.fn();
    const api = fakeApi({
      listChapters: vi.fn(async (): Promise<ChapterListRow[]> => chapters(["a", "A", "I"])),
      updateChapter: vi.fn(async () => {
        throw new Error("conflict");
      }),
    });
    const panel = new LeftPanel({ api, fileCache: cache, documentTitle: () => "Novel", onMessage });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    clickContextItem("Rename");
    const input = document.querySelector<HTMLInputElement>("[data-testid='modal-input']")!;
    input.value = "Renamed";
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();

    await vi.waitFor(() => expect(onMessage).toHaveBeenCalledWith(expect.stringContaining("conflict")));
    expect(cache.moveChapters).not.toHaveBeenCalled();
  });

  it("mirrors every title changed by renumbering", async () => {
    const cache = fakeFileCache();
    const api = fakeApi({
      listChapters: vi
        .fn(async (): Promise<ChapterListRow[]> => chapters(["a", "Opening 1", "I"]))
        .mockResolvedValueOnce(chapters(["a", "Opening 2", "I"]))
        .mockResolvedValueOnce(chapters(["a", "Opening 1", "I"])),
      renumberChapters: vi.fn(async () => ({
        status: { code: "ok", message: "ok" },
        renames: [{ id: "a", old_title: "Opening 2", new_title: "Opening 1" }],
      })),
    });
    const panel = new LeftPanel({ api, fileCache: cache, documentTitle: () => "Novel" });
    document.body.append(panel.element);
    await panel.load("d1");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    clickContextItem("Renumber");
    document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();

    await vi.waitFor(() =>
      expect(cache.moveChapters).toHaveBeenCalledWith("Novel", [
        {
          id: "a",
          from: { title: "Opening 2", act: "I", category: undefined },
          to: { title: "Opening 1", act: "I", category: undefined },
        },
      ]),
    );
    expect(cache.flush).toHaveBeenCalled();
  });
});

describe("LeftPanel filter bar", () => {
  const rows: ChapterListRow[] = [
    { id: "a", title: "Opening 1", act: "Act I", index: 0, category: "Chapter", pov: "Jael", pov_id: "k1", mentions: ["k2"], spoken: [] },
    { id: "b", title: "Opening 2", act: "Act I", index: 1, category: "Chapter", pov: "Tobi", pov_id: "k2", mentions: ["k1"], spoken: ["k2"] },
    { id: "c", title: "Turn 3", act: "Act II", index: 2, category: "Chapter", pov: "Tobi", pov_id: "k2", mentions: [], spoken: ["k1", "k2"] },
    { id: "k1", title: "Jael", act: "", index: 3, category: "Character", mentions: ["k2"], spoken: ["k1"] },
    { id: "k2", title: "Tobi", act: "", index: 4, category: "Character", mentions: [] },
  ];

  function bar() {
    return {
      method: document.querySelector<HTMLSelectElement>('[data-testid="chapter-filter-method"]')!,
      name: document.querySelector<HTMLInputElement>('[data-testid="chapter-filter-name"]')!,
      button: document.querySelector<HTMLButtonElement>('[data-testid="chapter-filter-apply"]')!,
    };
  }

  async function filter(method: string, name: string): Promise<void> {
    const { method: select, name: input, button } = bar();
    select.value = method;
    input.value = name;
    button.click();
    await vi.waitFor(() => undefined);
    await new Promise((resolve) => setTimeout(resolve, 0));
  }

  function shownIds(): string[] {
    return listRows().map((row) => row.dataset.chapterId!);
  }

  function actHeaders(): string[] {
    return Array.from(document.querySelectorAll<HTMLElement>("[data-testid='act-header']")).map((n) => n.textContent!);
  }

  async function mounted(
    overrides: Partial<LeftPanelApi> = {},
    options: {
      offline?: () => boolean;
      onMessage?: (text: string) => void;
      onMentionsFilter?: (title: string | null) => void;
      onSpokenFilter?: (title: string | null) => void;
    } = {},
  ) {
    const api = fakeApi({ listChapters: vi.fn(async () => rows), ...overrides });
    const panel = new LeftPanel({ api, ...options });
    document.body.append(panel.element);
    await panel.load("d1");
    return { api, panel };
  }

  it("sits above the chapter list", async () => {
    const { panel } = await mounted();

    expect(panel.element.firstElementChild?.getAttribute("data-testid")).toBe("chapter-filter-bar");
  });

  it("shows only the chapters whose POV is the matched character", async () => {
    const matchCharacter = vi.fn(async () => ({ id: "k2", title: "Tobi" }));
    await mounted({ matchCharacter });

    await filter("pov", "tobi");

    expect(matchCharacter).toHaveBeenCalledWith("d1", "tobi");
    expect(shownIds()).toEqual(["b", "c"]);
    expect([bar().method.value, bar().name.value]).toEqual(["pov", "Tobi"]);
  });

  it("shows only the chapters that mention the matched character, hiding empty acts and the characters", async () => {
    await mounted({ matchCharacter: vi.fn(async () => ({ id: "k1", title: "Jael" })) });

    await filter("mentions", "Jael");

    expect(shownIds()).toEqual(["b"]);
    expect(actHeaders()).toEqual(["Act I"]);
    expect([bar().method.value, bar().name.value]).toEqual(["mentions", "Jael"]);
  });

  it("shows only the manuscript chapters where the matched character speaks, hiding empty acts and the characters", async () => {
    await mounted({ matchCharacter: vi.fn(async () => ({ id: "k1", title: "Jael" })) });

    await filter("spoken", "jael");

    expect(shownIds()).toEqual(["c"]);
    expect(actHeaders()).toEqual(["Act II"]);
    expect([bar().method.value, bar().name.value]).toEqual(["spoken", "Jael"]);
  });

  it("filters on the chapters' current speakers, not the ones loaded with the document", async () => {
    const listChapters = vi.fn(async () => rows);
    await mounted({ listChapters, matchCharacter: vi.fn(async () => ({ id: "k2", title: "Tobi" })) });
    listChapters.mockResolvedValue(rows.map((row) => (row.id === "b" ? { ...row, spoken: [] } : row)));

    await filter("spoken", "Tobi");

    expect(shownIds()).toEqual(["c"]);
  });

  it("filters on the chapters' current mentions, not the ones loaded with the document", async () => {
    const listChapters = vi.fn(async () => rows);
    await mounted({ listChapters, matchCharacter: vi.fn(async () => ({ id: "k1", title: "Jael" })) });
    listChapters.mockResolvedValue(rows.map((row) => (row.id === "b" ? { ...row, mentions: [] } : row)));

    await filter("mentions", "Jael");

    expect(shownIds()).toEqual([]);
  });

  it("names the character a Mentions filter matched, and no character once the filter is not Mentions", async () => {
    const onMentionsFilter = vi.fn();
    const matchCharacter = vi.fn(async () => ({ id: "k1", title: "Jael" }));
    await mounted({ matchCharacter }, { onMentionsFilter });

    await filter("mentions", "jael");
    expect(onMentionsFilter).toHaveBeenLastCalledWith("Jael");

    await filter("pov", "jael");
    expect(onMentionsFilter).toHaveBeenLastCalledWith(null);

    await filter("mentions", "jael");
    matchCharacter.mockResolvedValueOnce(null as never);
    await filter("mentions", "nobody");
    expect(onMentionsFilter).toHaveBeenLastCalledWith(null);
  });

  it("names the character a Spoken filter matched, and no character once the filter is not Spoken", async () => {
    const onSpokenFilter = vi.fn();
    const onMentionsFilter = vi.fn();
    await mounted({ matchCharacter: vi.fn(async () => ({ id: "k1", title: "Jael" })) }, { onSpokenFilter, onMentionsFilter });

    await filter("spoken", "jael");
    expect(onSpokenFilter).toHaveBeenLastCalledWith("Jael");
    expect(onMentionsFilter).toHaveBeenLastCalledWith(null);

    await filter("mentions", "jael");
    expect(onSpokenFilter).toHaveBeenLastCalledWith(null);

    await filter("spoken", "jael");
    await filter("", "");
    expect(onSpokenFilter).toHaveBeenLastCalledWith(null);
  });

  it("names no character once another document clears a Mentions filter", async () => {
    const onMentionsFilter = vi.fn();
    const { panel } = await mounted({ matchCharacter: vi.fn(async () => ({ id: "k1", title: "Jael" })) }, { onMentionsFilter });
    await filter("mentions", "Jael");

    await panel.load("d2");

    expect(onMentionsFilter).toHaveBeenLastCalledWith(null);
  });

  it("filters manuscript chapters only, even when a character chapter mentions the character", async () => {
    await mounted({ matchCharacter: vi.fn(async () => ({ id: "k2", title: "Tobi" })) });

    await filter("mentions", "Tobi");

    expect(shownIds()).toEqual(["a"]);
  });

  it("blanks the bar and shows every chapter when the name matches no character", async () => {
    const matchCharacter = vi
      .fn()
      .mockResolvedValueOnce({ id: "k2", title: "Tobi" })
      .mockResolvedValueOnce(null);
    await mounted({ matchCharacter });
    await filter("pov", "Tobi");

    await filter("pov", "Nobody");

    expect(shownIds()).toEqual(["a", "b", "c", "k1", "k2"]);
    expect([bar().method.value, bar().name.value]).toEqual(["", ""]);
  });

  it("clears the filter without asking the server when no method is chosen", async () => {
    const matchCharacter = vi.fn(async () => ({ id: "k2", title: "Tobi" }));
    await mounted({ matchCharacter });
    await filter("pov", "Tobi");

    await filter("", "Tobi");

    expect(matchCharacter).toHaveBeenCalledTimes(1);
    expect(shownIds()).toEqual(["a", "b", "c", "k1", "k2"]);
    expect([bar().method.value, bar().name.value]).toEqual(["", ""]);
  });

  it("says filtering is unavailable offline", async () => {
    const matchCharacter = vi.fn(async () => ({ id: "k2", title: "Tobi" }));
    const onMessage = vi.fn();
    await mounted({ matchCharacter }, { offline: () => true, onMessage });

    await filter("pov", "Tobi");

    expect(matchCharacter).not.toHaveBeenCalled();
    expect(onMessage).toHaveBeenCalledWith("Unavailable offline.");
    expect(shownIds()).toEqual(["a", "b", "c", "k1", "k2"]);
  });

  it("keeps the selected chapter selected when the filter is cleared", async () => {
    const matchCharacter = vi.fn().mockResolvedValueOnce({ id: "k2", title: "Tobi" }).mockResolvedValueOnce(null);
    await mounted({ matchCharacter });
    await filter("pov", "Tobi");
    listRows()[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));

    await filter("pov", "Nobody");

    expect(document.querySelector<HTMLElement>(".chapter-row.is-selected")?.dataset.chapterId).toBe("b");
  });

  it("keeps the filter when the same document reloads", async () => {
    const { panel } = await mounted({ matchCharacter: vi.fn(async () => ({ id: "k2", title: "Tobi" })) });
    await filter("pov", "Tobi");

    await panel.reload();

    expect(shownIds()).toEqual(["b", "c"]);
  });

  it("clears the filter when another document loads", async () => {
    const { panel } = await mounted({ matchCharacter: vi.fn(async () => ({ id: "k2", title: "Tobi" })) });
    await filter("pov", "Tobi");

    await panel.load("d2");

    expect(shownIds()).toEqual(["a", "b", "c", "k1", "k2"]);
    expect([bar().method.value, bar().name.value]).toEqual(["", ""]);
  });

  it("clears the filter before a move, so the move sees every chapter", async () => {
    await mounted({ matchCharacter: vi.fn(async () => ({ id: "k2", title: "Tobi" })) });
    await filter("pov", "Tobi");

    listRows()[0].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 10, clientY: 10 }));
    clickContextItem("Move");

    expect(shownIds()).toEqual(["a", "b", "c", "k1", "k2"]);
    expect([bar().method.value, bar().name.value]).toEqual(["", ""]);
  });
});
