import { afterEach, describe, expect, it, vi } from "vitest";
import { renderAsync } from "docx-preview";

import type { ContactDetails, ExportTemplate } from "../src/renderer/api/exportTypes";
import { ApiClient } from "../src/renderer/api/client";
import { ApiError, type NamedFile } from "../src/renderer/api/http";
import { openExportDialog, type ExportDialogOptions } from "../src/renderer/layout/exportDialog";
import { LeftPanel } from "../src/renderer/layout/leftPanel";
import { PENGUIN, STANDARD, byTestId, choose, standardSettings } from "./export-fixtures";

vi.mock("docx-preview", () => ({ renderAsync: vi.fn() }));

const FILE: NamedFile = { name: "Linchpin.docx", content: new Blob(["docx"]) };
const CONTACT: ContactDetails = { legal_name: "Ann Berg", address: "", email: "", phone: "" };
const NO_CONTACT: ContactDetails = { legal_name: "", address: "", email: "", phone: "" };
const CHAPTERS = [
  { id: "c0", title: "Prologue 0" },
  { id: "c1", title: "Opening 1" },
  { id: "c2", title: "Setup 8" },
];

afterEach(() => {
  document.body.replaceChildren();
  vi.unstubAllGlobals();
  vi.mocked(renderAsync).mockReset();
});

interface World {
  author?: string;
  contact?: ContactDetails;
  templates?: ExportTemplate[];
  lastUsed?: string;
  chosenChapterId?: string | null;
  settingsSaved?: Promise<void>;
}

async function open(world: World = {}) {
  const templates = world.templates ?? [STANDARD, PENGUIN];
  const api = {
    listExportTemplates: vi.fn(async () => ({ templates, last_used_id: world.lastUsed ?? "standard" })),
    getContactDetails: vi.fn(async () => world.contact ?? CONTACT),
    getDocumentAttrs: vi.fn(async () => ({ author: world.author ?? "Ann Berg" })),
    getMe: vi.fn(async () => ({ user: { username: "abby" } })),
    listExportHeadings: vi.fn(async (_documentId: string, templateId: string) => [
      { chapter_id: "c0", lines: ["Prologue"] },
      { chapter_id: "c1", lines: templateId === "t1" ? ["1", "Opening"] : ["Chapter One"] },
      { chapter_id: "c2", lines: ["Chapter Two"] },
    ]),
    exportDocument: vi.fn(async () => FILE),
    rememberExportTemplate: vi.fn(async () => undefined),
  };
  const callbacks = {
    saveEdits: vi.fn(async () => true),
    saveFile: vi.fn(),
    editTemplates: vi.fn(async () => undefined),
    onMessage: vi.fn(),
  };
  openExportDialog({
    api: api as unknown as ExportDialogOptions["api"],
    documentId: "d1",
    documentTitle: "Linchpin",
    chapters: CHAPTERS,
    chosenChapterId: world.chosenChapterId ?? null,
    settingsSaved: world.settingsSaved ?? Promise.resolve(),
    ...callbacks,
  });
  await vi.waitFor(() => expect(headings()[0]).toBe("Prologue"));
  return { api, ...callbacks };
}

const texts = (testid: string): string[] =>
  Array.from(document.querySelectorAll(`[data-testid="${testid}"]`), (element) => element.textContent ?? "");
const headings = (): string[] => texts("export-heading");
const ticks = (): HTMLInputElement[] => Array.from(document.querySelectorAll<HTMLInputElement>("[data-testid='export-chapter']"));
const ticked = (): boolean[] => ticks().map((tick) => tick.checked);
const isWhole = (): boolean => byTestId<HTMLInputElement>("export-whole").checked;
const isOff = (testid: string): boolean => byTestId<HTMLButtonElement>(testid).disabled;
const isOpen = (): boolean => document.querySelector(".export-dialog") !== null;

describe("export dialog", () => {
  it("exports the whole document with the template used last, and remembers it", async () => {
    const { api, saveFile, onMessage } = await open({ lastUsed: "t1" });
    byTestId("export-confirm").click();
    await vi.waitFor(() => expect(isOpen()).toBe(false));
    expect(api.exportDocument).toHaveBeenCalledWith("d1", { template_id: "t1", format: "docx", chapter_ids: null });
    expect(saveFile).toHaveBeenCalledWith(FILE);
    expect(api.rememberExportTemplate).toHaveBeenCalledWith("d1", "t1");
    expect(onMessage).toHaveBeenCalledWith('Exported "Linchpin.docx".');
  });

  it("starts with the chapter it was opened on, and exports those ticked", async () => {
    const { api } = await open({ chosenChapterId: "c2" });
    expect(isWhole()).toBe(false);
    expect(ticks().map((tick) => tick.checked)).toEqual([false, false, true]);
    ticks()[0].click();
    byTestId("export-confirm").click();
    await vi.waitFor(() => expect(api.exportDocument).toHaveBeenCalled());
    expect(api.exportDocument).toHaveBeenCalledWith("d1", expect.objectContaining({ chapter_ids: ["c0", "c2"] }));
  });

  it("needs a ticked chapter", async () => {
    await open({ chosenChapterId: "c2" });
    ticks()[2].click();
    expect([isOff("export-confirm"), isOff("export-preview")]).toEqual([true, true]);
    byTestId("export-whole").click();
    expect(isOff("export-confirm")).toBe(false);
  });

  it("ticks every chapter with the whole document, and none when it is turned off again", async () => {
    await open();
    expect([isWhole(), ...ticked()]).toEqual([true, true, true, true]);
    byTestId("export-whole").click();
    expect([isWhole(), ...ticked()]).toEqual([false, false, false, false]);
  });

  it("goes back to the chapters that were ticked before the whole document", async () => {
    await open({ chosenChapterId: "c2" });
    ticks()[0].click();
    byTestId("export-whole").click();
    expect(ticked()).toEqual([true, true, true]);
    byTestId("export-whole").click();
    expect(ticked()).toEqual([true, false, true]);
  });

  it("is no longer the whole document once a chapter is unticked, even if it is ticked again", async () => {
    const { api } = await open();
    expect(ticks()[1].disabled).toBe(false);
    ticks()[1].click();
    expect([isWhole(), ...ticked()]).toEqual([false, true, false, true]);
    ticks()[1].click();
    expect([isWhole(), ...ticked()]).toEqual([false, true, true, true]);
    byTestId("export-confirm").click();
    await vi.waitFor(() =>
      expect(api.exportDocument).toHaveBeenCalledWith("d1", expect.objectContaining({ chapter_ids: ["c0", "c1", "c2"] })),
    );
  });

  it("shows each chapter's heading with the chosen template", async () => {
    await open();
    expect(headings()).toEqual(["Prologue", "Chapter One", "Chapter Two"]);
    choose("export-template", "t1");
    await vi.waitFor(() => expect(headings()[1]).toBe("1 / Opening"));
  });

  it("keeps the chosen template after the templates were edited", async () => {
    const { api, editTemplates } = await open();
    choose("export-template", "t1");
    byTestId("export-edit-templates").click();
    await vi.waitFor(() => expect(api.listExportTemplates).toHaveBeenCalledTimes(2));
    expect(editTemplates).toHaveBeenCalled();
    await vi.waitFor(() => expect(byTestId<HTMLSelectElement>("export-template").value).toBe("t1"));
  });

  it("exports nothing when the writer's edits cannot be saved", async () => {
    const { api, saveEdits, saveFile } = await open();
    saveEdits.mockResolvedValue(false);
    byTestId("export-confirm").click();
    await vi.waitFor(() => expect(byTestId("export-problem").textContent).toContain("could not be saved"));
    expect(api.exportDocument).not.toHaveBeenCalled();
    expect(saveFile).not.toHaveBeenCalled();
    expect(isOff("export-confirm")).toBe(false);
  });

  it("saves nothing when it is cancelled while the file is being built", async () => {
    const { api, saveFile } = await open();
    let finish: (file: NamedFile) => void = () => undefined;
    api.exportDocument.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    byTestId("export-confirm").click();
    await vi.waitFor(() => expect(api.exportDocument).toHaveBeenCalled());
    byTestId("export-cancel").click();
    finish(FILE);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(saveFile).not.toHaveBeenCalled();
    expect(api.rememberExportTemplate).not.toHaveBeenCalled();
  });

  it("names a chapter that cannot be read and stays open", async () => {
    const { api } = await open();
    api.exportDocument.mockRejectedValue(new ApiError(422, "chapter_unreadable: Setup 8: its file is missing"));
    byTestId("export-confirm").click();
    await vi.waitFor(() => expect(byTestId("export-problem").textContent).toBe("Setup 8: its file is missing"));
    expect(api.rememberExportTemplate).not.toHaveBeenCalled();
  });
});

describe("export warnings", () => {
  const warnings = (): string => byTestId("export-warnings").textContent ?? "";
  const settled = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0));

  it("has none when the byline and contact details are set", async () => {
    await open();
    await settled();
    expect(warnings()).toBe("");
  });

  it.each([
    [" ", "The document has no author"],
    ["abby", "The byline is your username"],
  ])("warns about the byline %j but still exports", async (author, warning) => {
    await open({ author, contact: { ...CONTACT, legal_name: " ", phone: "555" } });
    await vi.waitFor(() => expect(warnings()).toContain(warning));
    expect(isOff("export-confirm")).toBe(false);
  });

  it.each([" ", "abby"])("says that the legal name stands in for the author %j", async (author) => {
    await open({ author });
    await vi.waitFor(() => expect(warnings()).toContain('The byline will be your legal name, "Ann Berg".'));
    expect(document.querySelector("[data-testid='export-warnings'] .modal-warning")).toBeNull();
  });

  it("accepts a username that is the writer's own name", async () => {
    await open({ author: "abby", contact: { ...CONTACT, legal_name: "abby" } });
    await settled();
    expect(warnings()).toBe("");
  });

  it("reads the byline only after changed document settings are saved", async () => {
    let finish: () => void = () => undefined;
    const { api } = await open({ settingsSaved: new Promise((resolve) => (finish = resolve)) });
    await settled();
    expect(api.getDocumentAttrs).not.toHaveBeenCalled();
    byTestId("export-confirm").click();
    await settled();
    expect(api.exportDocument).not.toHaveBeenCalled();
    finish();
    await vi.waitFor(() => expect(api.exportDocument).toHaveBeenCalled());
    expect(api.getDocumentAttrs).toHaveBeenCalled();
  });

  it("warns about missing contact details only when a title page would show them", async () => {
    const settings = standardSettings();
    settings.title_page.contact_details = false;
    await open({ contact: NO_CONTACT, templates: [STANDARD, { ...PENGUIN, settings }] });
    await vi.waitFor(() => expect(warnings()).toContain("no contact details"));
    ticks()[0].click();
    expect(warnings()).toBe("");
    byTestId("export-whole").click();
    expect(warnings()).toContain("no contact details");
    choose("export-template", "t1");
    expect(warnings()).toBe("");
  });
});

describe("export preview", () => {
  const canExport = (): Promise<void> => vi.waitFor(() => expect(isOff("export-preview-confirm")).toBe(false));

  it("saves the file being shown without building it again", async () => {
    const { api, saveFile } = await open({ lastUsed: "t1" });
    byTestId("export-preview").click();
    await canExport();
    expect(api.rememberExportTemplate).not.toHaveBeenCalled();
    byTestId("export-preview-confirm").click();
    expect(api.exportDocument).toHaveBeenCalledTimes(1);
    expect(saveFile).toHaveBeenCalledWith(FILE);
    expect(api.rememberExportTemplate).toHaveBeenCalledWith("d1", "t1");
    expect(document.querySelector("[data-testid='modal']")).toBeNull();
  });

  it("goes back to the dialog with its choices unchanged", async () => {
    const { saveFile } = await open({ chosenChapterId: "c1" });
    byTestId("export-preview").click();
    await canExport();
    byTestId("export-preview-back").click();
    expect(ticks().map((tick) => tick.checked)).toEqual([false, true, false]);
    expect(isOff("export-confirm")).toBe(false);
    expect(saveFile).not.toHaveBeenCalled();
  });

  it("can still export a file it cannot display", async () => {
    vi.mocked(renderAsync).mockRejectedValue(new Error("bad file"));
    const { saveFile } = await open();
    byTestId("export-preview").click();
    await vi.waitFor(() => expect(byTestId("word-preview-status").textContent).toContain("cannot be displayed"));
    byTestId("export-preview-confirm").click();
    expect(saveFile).toHaveBeenCalledWith(FILE);
  });

  it("gives the same reason as an export and cannot export", async () => {
    const { api } = await open();
    api.exportDocument.mockRejectedValue(new ApiError(422, "chapter_unreadable: Setup 8: its file is missing"));
    byTestId("export-preview").click();
    await vi.waitFor(() => expect(byTestId("word-preview-status").textContent).toBe("Setup 8: its file is missing"));
    expect(isOff("export-preview-confirm")).toBe(true);
  });
});

describe("export in the chapter list's menu", () => {
  it("is offered on chapters, not on characters, and not offline", async () => {
    let offline = false;
    const onExport = vi.fn();
    const listChapters = vi.fn(async () => [
      { id: "c1", title: "Opening 1", act: "", index: 0, category: "Chapter" },
      { id: "m1", title: "Mary", act: "", index: 1, category: "Character" },
    ]);
    const panel = new LeftPanel({ api: { listChapters } as never, onExport, offline: () => offline });
    document.body.append(panel.element);
    await panel.load("d1");
    const exportItem = (index: number): HTMLButtonElement | undefined => {
      document.querySelector("[data-testid='context-menu']")?.remove();
      document.querySelectorAll("[data-testid='chapter-row']")[index].dispatchEvent(new MouseEvent("contextmenu", { bubbles: true }));
      return Array.from(document.querySelectorAll<HTMLButtonElement>(".context-item")).find((item) => item.textContent === "Export…");
    };

    exportItem(0)!.click();
    expect(onExport).toHaveBeenCalledWith("c1");
    expect(exportItem(1)).toBeUndefined();
    offline = true;
    expect(exportItem(0)!.disabled).toBe(true);
  });
});

describe("the exported file's name", () => {
  it("comes from the response", async () => {
    const headers = { "Content-Disposition": "attachment; filename*=UTF-8''%C3%89t%C3%A9%20-%20Chapter%20Six.docx" };
    vi.stubGlobal("fetch", vi.fn(async () => new Response("docx", { headers })));
    const file = await new ApiClient().exportDocument("d1", { template_id: "standard", format: "docx", chapter_ids: ["c1"] });
    expect(file.name).toBe("Été - Chapter Six.docx");
    expect(file.content.size).toBe(4);
  });
});
