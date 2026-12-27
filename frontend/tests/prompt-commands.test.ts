import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "../src/renderer/api/http";
import { analyseOpenChapter } from "../src/renderer/layout/analyseChapter";
import { mountShell } from "../src/renderer/main";

const CHAPTER = '---\nid: c1\ntitle: Opening 1\ncategory: Chapter\n---\n\n<span data-par-id="p1">\nMary sat.\n</span>\n';
const ANALYSED = CHAPTER.replace('data-par-id="p1"', 'data-par-id="p1" data-mentions="Mary"');

afterEach(() => {
  document.body.replaceChildren();
  window.localStorage.clear();
});

async function settle(): Promise<void> {
  for (let tick = 0; tick < 5; tick += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

async function openShell(openFirstChapter = true) {
  let finish!: (outcome: { complete: boolean }) => void;
  let fail!: (error: Error) => void;
  const api = {
    getAuthConfig: vi.fn(async () => ({ login_required: false, providers: [] })),
    getMe: vi.fn(async () => ({
      user: { id: "u-1", username: "w", email: "", display_name: "", avatar_url: "" },
      password_change_required: false,
      twoFactorEnabled: true,
      twoFactorMethod: "totp",
    })),
    getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: "raw" })),
    putAppState: vi.fn(async () => ({})),
    listDocuments: vi.fn(async () => []),
    listChapters: vi.fn(async () => [
      { id: "c1", title: "Opening 1", act: "", index: 0, category: "Chapter" },
      { id: "c2", title: "Opening 2", act: "", index: 1, category: "Chapter" },
    ]),
    getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "", author: "", narrative_perspective: "" })),
    getDocumentMentions: vi.fn(async () => ({ mentions: {} })),
    getChapterDocument: vi.fn(async () => ({ content: CHAPTER, summary: null })),
    saveChapterDocument: vi.fn(async () => ({ content: CHAPTER, summary: null })),
    sendPrompt: vi.fn(async () => ({ reply: "hello" })),
    analysePov: vi.fn(async () => ({
      paragraphs: [[{ start: 0, end: 9, problem: "Head hop", explanation: "He cannot know.", ignored: false }]],
    })),
    setPovSentenceIgnored: vi.fn(async () => ({ ignored: true })),
    getPovResults: vi.fn(async (_chapterId: string, paragraphs: string[]) => ({
      paragraphs: paragraphs.map(() => ({ analysed: false, problems: [] as unknown[] })),
    })),
    analyseChapter: vi.fn(
      () =>
        new Promise<{ complete: boolean }>((resolve, reject) => {
          finish = resolve;
          fail = reject;
        }),
    ),
  };
  mountShell(document.body, { api: api as never, bridge: { openExternal: vi.fn() } as never });
  await settle();
  if (openFirstChapter) {
    await openRow(0);
  }
  return { api, finish: (complete: boolean) => finish({ complete }), fail: (error: Error) => fail(error) };
}

async function openRow(index: number): Promise<void> {
  document.querySelectorAll<HTMLElement>("[data-testid='chapter-row']")[index].click();
  await settle();
}

async function prompt(text: string): Promise<void> {
  const chat = document.querySelector<HTMLTextAreaElement>(".chat-line")!;
  chat.value = text;
  chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  await settle();
}

function isLocked(): boolean {
  return document.querySelector(".edit-panel.is-busy") !== null;
}

function page(): string {
  return document.body.textContent ?? "";
}

it("lists the commands for an unknown one, and never sends a command to the model", async () => {
  const { api } = await openShell();

  await prompt("/analyze");

  expect(page()).toContain('Unknown command "/analyze"');
  expect(page()).toContain("/analyse-chapter-mentions — ");
  expect(api.sendPrompt).not.toHaveBeenCalled();
});

it("still sends other prompts to the model", async () => {
  const { api } = await openShell();

  await prompt("and/or?");

  expect(api.sendPrompt).toHaveBeenCalledWith("and/or?", "d1");
});

it("locks the chapter while it is analysed, then shows the server's version", async () => {
  const { api, finish } = await openShell();
  await prompt("/analyse-chapter-mentions");

  expect(api.analyseChapter).toHaveBeenCalledWith("c1");
  expect(api.saveChapterDocument).not.toHaveBeenCalled();
  expect(isLocked()).toBe(true);
  expect(document.querySelector(".cm-content")!.getAttribute("contenteditable")).toBe("false");

  api.getChapterDocument.mockResolvedValue({ content: ANALYSED, summary: null });
  api.getDocumentMentions.mockClear();
  api.listChapters.mockClear();
  finish(true);
  await settle();

  expect(isLocked()).toBe(false);
  expect(document.querySelector(".cm-content")!.textContent).toContain('data-mentions="Mary"');
  expect(api.getDocumentMentions).toHaveBeenCalledWith("d1");
  expect(api.listChapters).toHaveBeenCalledWith("d1");
  expect(page()).toContain("Chapter analysed.");
});

it("refuses a second analysis of the chapter being analysed", async () => {
  const { api } = await openShell();
  await prompt("/analyse-chapter-mentions");

  await prompt("/analyse-chapter-mentions");

  expect(api.analyseChapter).toHaveBeenCalledTimes(1);
  expect(page()).toContain("This chapter is already being analysed.");
});

it("says so when the model did not judge the whole chapter, and still shows the server's version", async () => {
  const { api, finish } = await openShell();
  await prompt("/analyse-chapter-mentions");
  api.getChapterDocument.mockClear();

  finish(false);
  await settle();

  expect(page()).toContain("did not judge every paragraph");
  expect(api.getChapterDocument).toHaveBeenCalledTimes(1);
  expect(isLocked()).toBe(false);
});

it("unlocks the chapter and reports an analysis that failed", async () => {
  const { fail } = await openShell();
  await prompt("/analyse-chapter-mentions");

  fail(new ApiError(503, "the analysis cannot run: OPENAI_API_KEY is not set"));
  await settle();

  expect(isLocked()).toBe(false);
  expect(page()).toContain("OPENAI_API_KEY is not set");
  expect(page()).not.toContain("Chapter analysed.");
});

it("leaves another chapter editable during the analysis, and does not replace it afterwards", async () => {
  const { api, finish } = await openShell();
  await prompt("/analyse-chapter-mentions");

  await openRow(1);
  expect(isLocked()).toBe(false);
  await openRow(0);
  expect(isLocked()).toBe(true);
  await openRow(1);
  api.getChapterDocument.mockClear();
  finish(true);
  await settle();

  expect(api.getChapterDocument).not.toHaveBeenCalled();
});

it("asks for a chapter when none is open", async () => {
  const { api } = await openShell(false);

  await prompt("/analyse-chapter-mentions");

  expect(page()).toContain("Open a chapter to analyse it.");
  expect(api.analyseChapter).not.toHaveBeenCalled();
});

function editPanelWith(saved: object | null) {
  const steps: string[] = [];
  return {
    steps,
    editPanel: {
      currentChapter: () => "c1",
      isLocked: () => false,
      isDirty: () => true,
      save: async () => {
        steps.push("save");
        return saved as never;
      },
      lockWhile: async <Result>(_chapterId: string, work: () => Promise<Result>) => {
        steps.push("lock");
        return work();
      },
    },
    api: {
      analyseChapter: async () => {
        steps.push("analyse");
        return { complete: true };
      },
    },
  };
}

it.each([
  ["saves local changes before the analysis", {}, ["save", "lock", "analyse"]],
  ["analyses nothing when the save fails", null, ["save"]],
])("%s", async (_name, saved, expected) => {
  const { steps, editPanel, api } = editPanelWith(saved);

  await analyseOpenChapter({ api, editPanel, onMessage: vi.fn(), onAnalysed: vi.fn() });

  expect(steps).toEqual(expected);
});

it("analyses the caret's paragraph and explains a marked sentence under the pointer", async () => {
  const { api } = await openShell();

  await prompt("/analyse-pov");

  expect(api.analysePov).toHaveBeenCalledWith("c1", ["Mary sat."], "", []);
  expect(api.sendPrompt).not.toHaveBeenCalled();
  const strip = document.querySelector("[data-testid='panel-response']")!;
  expect(strip.textContent).toBe("Head hop: He cannot know.Ignore in this sentence");
  const mark = document.querySelector(".pov-problem")!;
  expect(mark.textContent).toBe("Mary sat.");
  mark.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
  expect(document.querySelector(".note-tooltip:not([hidden])")?.textContent).toBe("Head hop: He cannot know.");
  expect(strip.textContent).toBe("Head hop: He cannot know.Ignore in this sentence");
});

it("shows the remembered point-of-view problems when a chapter opens, and looks again after a save", async () => {
  const { api } = await openShell(false);
  api.getPovResults.mockResolvedValue({
    paragraphs: [{ analysed: true, problems: [{ start: 0, end: 9, problem: "Head hop", explanation: "He cannot know.", ignored: false }] }],
  });

  await openRow(0);

  expect(api.getPovResults).toHaveBeenCalledWith("c1", ["Mary sat.", ""]);
  expect(document.querySelector(".pov-problem")?.textContent).toBe("Mary sat.");

  api.getPovResults.mockClear();
  document.querySelector<HTMLButtonElement>("[data-testid='save-button']")!.click();
  await settle();
  expect(api.getPovResults).toHaveBeenCalledTimes(1);
});

it("ignores a right-clicked sentence and takes its mark away", async () => {
  const { api } = await openShell();
  await prompt("/analyse-pov");
  document.querySelector(".pov-problem")!.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  const problem = { start: 0, end: 9, problem: "Head hop", explanation: "He cannot know.", ignored: true };
  api.getPovResults.mockResolvedValue({ paragraphs: [{ analysed: true, problems: [problem] }] });

  const strip = document.querySelector("[data-testid='panel-response']")!;
  Array.from(strip.querySelectorAll("button")).find((button) => button.textContent === "Ignore in this sentence")!.click();
  await settle();

  expect(api.setPovSentenceIgnored).toHaveBeenCalledWith("c1", "Mary sat.", true);
  expect(document.querySelector(".pov-problem")).toBeNull();
});

it("analyses the open chapter's paragraphs with /analyse-chapter-pov", async () => {
  const { api } = await openShell();

  await prompt("/analyse-chapter-pov");
  await settle();

  expect(api.analysePov).toHaveBeenCalledWith("c1", ["Mary sat."], "", []);
  expect(api.sendPrompt).not.toHaveBeenCalled();
  expect(document.querySelector(".pov-problem")?.textContent).toBe("Mary sat.");
  expect(page()).toContain("Found 1 point-of-view problem in the chapter.");
});

it("ignores a listed sentence and takes its mark away, and can stop ignoring it", async () => {
  const { api } = await openShell();
  const problem = { start: 0, end: 9, problem: "Head hop", explanation: "He cannot know.", ignored: false };
  const strip = document.querySelector("[data-testid='panel-response']")!;
  const click = async (label: string): Promise<void> => {
    Array.from(strip.querySelectorAll("button")).find((button) => button.textContent === label)!.click();
    await settle();
  };
  await prompt("/analyse-pov");
  api.getPovResults.mockResolvedValue({ paragraphs: [{ analysed: true, problems: [{ ...problem, ignored: true }] }] });

  await click("Ignore in this sentence");

  expect(api.setPovSentenceIgnored).toHaveBeenCalledWith("c1", "Mary sat.", true);
  expect(document.querySelector(".pov-problem")).toBeNull();
  expect(strip.textContent).toBe("Ignored: Head hop: He cannot know.Stop ignoring");

  api.getPovResults.mockResolvedValue({ paragraphs: [{ analysed: true, problems: [problem] }] });
  await click("Stop ignoring");

  expect(api.setPovSentenceIgnored).toHaveBeenLastCalledWith("c1", "Mary sat.", false);
  expect(document.querySelector(".pov-problem")?.textContent).toBe("Mary sat.");
  expect(strip.textContent).toBe("Head hop: He cannot know.Ignore in this sentence");
});
