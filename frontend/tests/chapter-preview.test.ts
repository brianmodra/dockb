import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderAsync } from "docx-preview";

import type { ExportTemplatesResponse, TemplateSettings } from "../src/renderer/api/exportTypes";
import type { DocumentContentResponse } from "../src/renderer/api/types";
import { ChapterPreview } from "../src/renderer/layout/chapterPreview";
import { EditPanel } from "../src/renderer/layout/editPanel";
import { mountShell } from "../src/renderer/main";
import { ChapterViewStore } from "../src/renderer/state/chapterViewStore";
import { byTestId, PENGUIN, STANDARD } from "./export-fixtures";

vi.mock("docx-preview", () => ({ renderAsync: vi.fn() }));

const PENGUIN_ON_10PT = { ...PENGUIN, settings: { ...PENGUIN.settings, body: { ...PENGUIN.settings.body, size_pt: 10 } } };
const TEXT_OF: Record<string, string> = {
  c1: '---\nid: c1\ntitle: Opening\n---\n\n<span data-par-id="p1">\nRain fell.\n</span>',
  c2: '---\nid: c2\ntitle: Second\n---\n\n<span data-par-id="p2">\nSnow fell.\n</span>',
  k1: '---\nid: k1\ntitle: Karakas\ncategory: Character\nfirst_name: Kiral\n---\n\n<span data-par-id="p3">\nTall.\n</span>',
};

const settle = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 5));
const answer = (content: string): DocumentContentResponse => ({ content, summary: null, warnings: [] });

const previewExportTemplate = vi.fn<(documentId: string, settings: TemplateSettings, chapterId: string | null) => Promise<Blob>>();
const saveChapterDocument = vi.fn<(chapterId: string, content: string) => Promise<DocumentContentResponse>>();
const listExportTemplates = vi.fn<(documentId?: string) => Promise<ExportTemplatesResponse>>();
const rememberExportTemplate = vi.fn(async () => undefined);
const putAppState = vi.fn(async (state: Record<string, unknown>) => state);

/** Files whose rendering is a page with the given text. */
const textOfFile = new Map<Blob, string>();
function file(text: string): Blob {
  const blob = new Blob([text]);
  textOfFile.set(blob, text);
  return blob;
}

const tab = (name: string): HTMLButtonElement => byTestId<HTMLButtonElement>(`chapter-tab-${name}`);
const selectedTab = (): string | undefined => document.querySelector<HTMLElement>(".chapter-tab[aria-selected='true']")?.dataset.testid;
const editor = (): HTMLElement => document.querySelector<HTMLElement>(".edit-scroll")!;
const preview = (): HTMLElement => byTestId("chapter-preview");
const templates = (): HTMLSelectElement => byTestId<HTMLSelectElement>("chapter-preview-template");
const shownPages = (): string | undefined =>
  preview().querySelector(".word-preview-pages")?.firstElementChild?.shadowRoot?.querySelector("section")?.textContent ?? undefined;
const response = (): string => (byTestId("panel-response").hidden ? "" : byTestId("panel-response").textContent!);
const log = (): string => byTestId("message-log").textContent!;

function pickTemplate(id: string): void {
  templates().value = id;
  templates().dispatchEvent(new Event("change"));
}

async function clickChapter(chapterId: string): Promise<void> {
  document.querySelector<HTMLElement>(`[data-testid='chapter-row'][data-chapter-id='${chapterId}']`)!.click();
  await settle();
}

async function openPreview(): Promise<void> {
  tab("preview").click();
  await settle();
}

function press(key: string): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { key, ctrlKey: true, bubbles: true, cancelable: true });
  document.body.dispatchEvent(event);
  return event;
}

function expectWysiwyg(): void {
  expect(selectedTab()).toBe("chapter-tab-wysiwyg");
  expect([editor().hidden, preview().hidden, templates().hidden]).toEqual([false, true, true]);
  expect(byTestId("edit-panel").dataset.mode).toBe("wysiwyg");
}

let layout: ReturnType<typeof mountShell>;

async function start({ raw = false, electron = false } = {}): Promise<void> {
  const api = {
    getAuthConfig: async () => ({ login_required: false, providers: [] }),
    getMe: async () => ({
      user: { id: "u-1", username: "ann", email: "a@b.c", display_name: "Ann", avatar_url: "" },
      password_change_required: false,
    }),
    getAppState: async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: raw ? "raw" : null, raw_markdown_enabled: raw }),
    putAppState,
    listDocuments: async () => [],
    listChapters: async () => [
      { id: "c1", title: "Opening", act: "", index: 0 },
      { id: "c2", title: "Second", act: "", index: 1 },
      { id: "k1", title: "Karakas", act: "", index: 2, category: "Character" },
    ],
    getDocument: async () => ({ attrs: { id: "d1", title: "Book", author: "" } }),
    getDocumentAttrs: async () => ({ id: "d1", title: "Book", author: "", narrative_perspective: "" }),
    getNarrativePerspectives: async () => ({ perspectives: [] }),
    getDocumentMentions: async () => ({ mentions: {} }),
    getChapterDocument: async (chapterId: string) => answer(TEXT_OF[chapterId]),
    saveChapterDocument,
    listExportTemplates,
    previewExportTemplate,
    rememberExportTemplate,
  };
  const files = new Map<string, string>();
  if (electron) {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
  }
  const bridge = {
    openExternal: async () => undefined,
    ...(electron
      ? {
          isElectron: true,
          chooseCacheDirectory: async () => "/cache",
          setCacheRoot: async () => undefined,
          cacheRead: async (path: string) => files.get(path) ?? null,
          cacheWrite: async (path: string, text: string) => void files.set(path, text),
          cacheDelete: async (path: string) => void files.delete(path),
          cacheRename: async () => undefined,
          cacheMoveDirectory: async () => undefined,
          cacheList: async () => Array.from(files.keys()),
        }
      : {}),
  };
  layout = mountShell(document.body, { api: api as never, bridge: bridge as never });
  await settle();
  await clickChapter("c1");
}

/** An edit panel without the rest of the window, with c1 open. */
async function openBarePanel(): Promise<{ panel: EditPanel; viewStore: ChapterViewStore }> {
  const panel = new EditPanel({ api: { getChapterDocument: async (id) => answer(TEXT_OF[id]), saveChapterDocument } });
  const viewStore = new ChapterViewStore({ user: "ann" });
  panel.viewStore = viewStore;
  panel.attachPreview(
    new ChapterPreview({
      api: { listExportTemplates, previewExportTemplate },
      documentId: () => "d1",
      saveEdits: async () => null,
      onFailure: () => undefined,
      onMessage: () => undefined,
    }),
  );
  document.body.append(panel.element);
  await panel.open("c1");
  return { panel, viewStore };
}

function edit(text: string): void {
  const paragraph = document.querySelector<HTMLElement>("[data-testid='wysiwyg-view'] p")!;
  paragraph.textContent = text;
}

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(renderAsync).mockImplementation(async (blob, body) => {
    body.innerHTML = `<section class="docx"><article><p>${textOfFile.get(blob as Blob)}</p></article></section>`;
  });
  listExportTemplates.mockResolvedValue({ templates: [STANDARD, PENGUIN_ON_10PT], last_used_id: PENGUIN.id });
  previewExportTemplate.mockImplementation(async (_document, settings, chapterId) => file(`${chapterId} at ${settings.body.size_pt}pt`));
  saveChapterDocument.mockImplementation(async (_chapterId, content) => answer(content));
});

afterEach(() => {
  document.body.replaceChildren();
  vi.clearAllMocks();
});

describe("the Preview tab", () => {
  it("shows the open chapter in the template the document was last exported with", async () => {
    await start();
    expect(templates().hidden).toBe(true);
    await openPreview();

    expect(selectedTab()).toBe("chapter-tab-preview");
    expect(shownPages()).toBe("c1 at 10pt");
    expect(previewExportTemplate).toHaveBeenCalledWith("d1", PENGUIN_ON_10PT.settings, "c1");
    expect([editor().hidden, preview().hidden]).toEqual([true, false]);
  });

  it("puts the template pulldown, named only for screen readers, between the tabs and the title", async () => {
    await start();
    await openPreview();
    expect(Array.from(byTestId("chapter-bar").children)).toEqual([
      document.querySelector(".chapter-tabs"),
      templates(),
      byTestId("chapter-header"),
    ]);
    expect(templates().hidden).toBe(false);
    expect(templates().getAttribute("aria-label")).toBe("Template");
    expect(Array.from(templates().options, ({ text }) => text)).toEqual(["Standard manuscript", "Penguin"]);
    expect(byTestId("chapter-bar").textContent).not.toContain("Template");
  });

  it("builds the preview again when another template is picked, without changing the export's own choice", async () => {
    await start();
    await openPreview();
    pickTemplate(STANDARD.id);
    await settle();
    expect(shownPages()).toBe("c1 at 12pt");
    expect(rememberExportTemplate).not.toHaveBeenCalled();

    tab("wysiwyg").click();
    await openPreview();
    expect(templates().value).toBe(STANDARD.id);
    expect(shownPages()).toBe("c1 at 12pt");
  });

  it("shows the template picked last, even when an earlier one finishes later", async () => {
    await start();
    await openPreview();
    let finishFirst: (blob: Blob) => void = () => undefined;
    previewExportTemplate.mockImplementationOnce(() => new Promise((resolve) => (finishFirst = resolve)));
    pickTemplate(STANDARD.id);
    pickTemplate(PENGUIN.id);
    await settle();
    finishFirst(file("too late"));
    await settle();
    expect(shownPages()).toBe("c1 at 10pt");
  });

  it("does nothing when it is clicked while it is already selected", async () => {
    await start();
    await openPreview();
    const page = preview().querySelector(".word-preview-pages")!.firstElementChild;
    await openPreview();
    expect(previewExportTemplate).toHaveBeenCalledTimes(1);
    expect(listExportTemplates).toHaveBeenCalledTimes(1);
    expect(preview().querySelector(".word-preview-pages")!.firstElementChild).toBe(page);
    expect(selectedTab()).toBe("chapter-tab-preview");
  });

  it("builds the preview again when the server's copy of the chapter is shown anew", async () => {
    const { panel } = await openBarePanel();
    tab("preview").click();
    await settle();
    await panel.load("c1");
    await settle();
    expect(previewExportTemplate).toHaveBeenCalledTimes(2);
    panel.showSavedFrontMatter("c1", TEXT_OF.c1.replace("Opening", "Prologue"));
    await settle();
    expect(previewExportTemplate).toHaveBeenCalledTimes(3);
  });

  it("saves unsaved edits before it builds", async () => {
    await start();
    edit("Hail fell.");
    await settle();
    await openPreview();
    expect(saveChapterDocument.mock.calls[0][1]).toContain("Hail fell.");
    expect(saveChapterDocument.mock.invocationCallOrder[0]).toBeLessThan(previewExportTemplate.mock.invocationCallOrder[0]);
  });

  it("does not save a chapter without edits", async () => {
    await start();
    await openPreview();
    expect(saveChapterDocument).not.toHaveBeenCalled();
  });
});

describe("a preview that fails", () => {
  it("says in the response area why the edits could not be saved, and builds nothing", async () => {
    await start();
    edit("Hail fell.");
    await settle();
    saveChapterDocument.mockRejectedValue(new Error("disk full"));
    await openPreview();
    expect(response()).toContain("disk full");
    expect(previewExportTemplate).not.toHaveBeenCalled();
    expect(shownPages()).toBeUndefined();
  });

  it("says in the response area why the file could not be built, until a build succeeds", async () => {
    await start();
    previewExportTemplate.mockRejectedValueOnce(new Error("no reply"));
    await openPreview();
    expect(response()).toContain("no reply");
    expect(preview().textContent).not.toContain("no reply");

    pickTemplate(STANDARD.id);
    await settle();
    expect(response()).toBe("");
    expect(shownPages()).toBe("c1 at 12pt");
  });

  it("says in the response area why the templates could not be loaded, and that a file cannot be displayed", async () => {
    await start();
    listExportTemplates.mockRejectedValueOnce(new Error("no templates"));
    await openPreview();
    expect(response()).toContain("no templates");

    vi.mocked(renderAsync).mockRejectedValueOnce(new Error("bad file"));
    tab("wysiwyg").click();
    await openPreview();
    expect(response()).toContain("cannot be displayed here");
  });

  it("takes only its own message away when the writer leaves", async () => {
    await start();
    previewExportTemplate.mockRejectedValue(new Error("no reply"));
    await openPreview();
    tab("wysiwyg").click();
    expect(response()).toBe("");

    await openPreview();
    layout.showResponse([{ text: "A reply" }]);
    tab("wysiwyg").click();
    expect(response()).toBe("A reply");
  });

  it("reports in the message log a save that fails after the writer has left the preview", async () => {
    await start();
    edit("Hail fell.");
    await settle();
    let failSave: (error: Error) => void = () => undefined;
    saveChapterDocument.mockImplementation(() => new Promise((_resolve, reject) => (failSave = reject)));
    await openPreview();
    tab("wysiwyg").click();
    failSave(new Error("disk full"));
    await settle();
    expect(response()).toBe("");
    expect(log()).toContain("disk full");
  });
});

describe("leaving the preview", () => {
  it("goes to the view of the tab clicked", async () => {
    await start({ raw: true });
    await openPreview();
    tab("raw").click();
    expect(selectedTab()).toBe("chapter-tab-raw");
    expect([editor().hidden, preview().hidden]).toEqual([false, true]);
    await openPreview();
    tab("wysiwyg").click();
    expectWysiwyg();
  });

  it.each([
    ["another chapter", "c2"],
    ["a Character chapter", "k1"],
  ])("opens %s in the WYSIWYG editor, even when the preview was reached from raw", async (_name, chapterId) => {
    await start({ raw: true });
    await openPreview();
    await clickChapter(chapterId);
    expectWysiwyg();
    expect(byTestId("chapter-header").textContent).toContain(chapterId === "c2" ? "Second" : "Kiral");
  });

  it("jumps to a place in the text in the WYSIWYG editor", async () => {
    await start({ raw: true });
    await openPreview();
    layout.runResponseButton({ label: "Go", function: "highlight", args: { chapter_id: "c1", paragraph_id: "p1" } });
    await settle();
    expectWysiwyg();
    expect(log()).not.toContain("Highlighting works in WYSIWYG chapters.");
  });

  it("returns to the WYSIWYG editor when the app goes offline, and turns the tab off", async () => {
    await start({ electron: true });
    await openPreview();
    byTestId("connectivity-toggle").click();
    await settle();
    Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']"))
      .find((button) => button.textContent === "Yes")!
      .click();
    await settle();
    expectWysiwyg();
    expect(tab("preview").disabled).toBe(true);
    expect(tab("preview").title).toBe("Unavailable offline.");
  });

  it("drops a preview that is still being built", async () => {
    await start();
    let finish: (blob: Blob) => void = () => undefined;
    previewExportTemplate.mockImplementationOnce(() => new Promise((resolve) => (finish = resolve)));
    await openPreview();
    await clickChapter("c2");
    finish(file("too late"));
    await settle();
    expectWysiwyg();
    expect(shownPages()).toBeUndefined();
  });

  it("never stores the preview as the mode to start in", async () => {
    await start({ raw: true });
    putAppState.mockClear();
    await openPreview();
    expect(JSON.stringify(putAppState.mock.calls)).not.toContain("edit_mode");
  });

  it("keeps the remembered position, which cannot be measured while the text is hidden", async () => {
    const { panel, viewStore } = await openBarePanel();
    const remember = vi.spyOn(viewStore, "set");
    tab("preview").click();
    expect(remember).toHaveBeenCalledTimes(1);
    panel.rememberView();
    await panel.save();
    await panel.open("c2");
    expect(remember).toHaveBeenCalledTimes(1);
  });
});

describe("what the preview turns off", () => {
  it("is off for a Character chapter and before a chapter is open", async () => {
    await start();
    expect(tab("preview").disabled).toBe(false);
    await clickChapter("k1");
    expect(tab("preview").disabled).toBe(true);
    expect(tab("preview").title).toBe("Character chapters are not exported, so they have no preview.");
    document.body.replaceChildren();
    window.localStorage.clear();
    mountShell(document.body, { api: { getAppState: async () => ({}) } as never, bridge: {} as never });
    expect(tab("preview").disabled).toBe(true);
  });

  it("hides the search bar, and Ctrl-F does nothing", async () => {
    await start();
    const search = byTestId("editor-search");
    await openPreview();
    expect(search.hidden).toBe(true);
    expect(press("f").defaultPrevented).toBe(true);
    expect(document.activeElement).not.toBe(byTestId("editor-search-input"));

    tab("wysiwyg").click();
    expect(search.hidden).toBe(false);
    press("f");
    expect(document.activeElement).toBe(byTestId("editor-search-input"));
  });

  it("closes an open menu, and ignores formatting and quote commands without a message", async () => {
    await start();
    layout.showMenu([{ button: { label: "Replace", function: "nothing" } }]);
    await openPreview();
    expect(response()).toBe("");

    const logged = log();
    layout.runResponseButton({ label: "Bold", function: "format", args: { toggle: "bold" } });
    layout.runResponseButton({ label: "Quote", function: "quote", args: { layout: "reading", paragraph_ids: ["p1"] } });
    await settle();
    expect(log()).toBe(logged);
    expect(selectedTab()).toBe("chapter-tab-preview");
    expect(saveChapterDocument).not.toHaveBeenCalled();
    expect(byTestId("save-button").hidden).toBe(true);
  });
});
