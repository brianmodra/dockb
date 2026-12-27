import { TextSelection } from "prosemirror-state";
import { afterEach, expect, it, vi } from "vitest";
import type { PovProblem, WordNote } from "../src/renderer/api/types";
import { EditPanel } from "../src/renderer/layout/editPanel";
import { AppLayout } from "../src/renderer/layout/layout";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";
import { mountShell } from "../src/renderer/main";

const QUOTE_SENTENCE = '"Leaving hurts," she said.';
const TEXT = `He ran. ${QUOTE_SENTENCE}`;
const CONTENT =
  '---\nid: c1\ntitle: Opening 1\ncategory: Chapter\n---\n\n<span data-par-id="p1">\n' +
  'He ran. &quot;<span speaker="Mary" utterance="u-1">Leaving hurts,</span>&quot; she said.\n</span>\n';
const HEAD_HOP: PovProblem = { start: 8, end: TEXT.length, problem: "Head hop", explanation: "He cannot know.", ignored: false };
const GERUND: WordNote = { kind: "gerund", start: 9, end: 16, message: "A gerund." };
const IN_PLAIN_TEXT = 3;
const IN_GERUND = 12;
const AFTER_QUOTE = TEXT.length - 3;

afterEach(() => {
  document.body.replaceChildren();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

async function settle(): Promise<void> {
  for (let tick = 0; tick < 5; tick += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

const lines = (): string[] =>
  Array.from(document.querySelectorAll<HTMLElement>(".response-area:not([hidden]) > *"), (line) => line.textContent ?? "");

const logged = (): string[] =>
  Array.from(document.querySelectorAll<HTMLElement>("[data-testid='message-log'] .message-line"), (line) => line.textContent ?? "").filter(
    (line) => /^(Head hop|Suggestion|A gerund)/.test(line),
  );

async function openChapter(problems: PovProblem[] = [HEAD_HOP]) {
  const setContent = vi.spyOn(WysiwygView.prototype, "setContent");
  const closeMenu = vi.spyOn(AppLayout.prototype, "closeMenu");
  const load = vi.spyOn(EditPanel.prototype, "load");
  const api = {
    getAuthConfig: vi.fn(async () => ({ login_required: false, providers: [] })),
    getMe: vi.fn(async () => ({
      user: { id: "u-1", username: "w", email: "", display_name: "", avatar_url: "" },
      password_change_required: false,
      twoFactorEnabled: true,
      twoFactorMethod: "totp",
    })),
    getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
    putAppState: vi.fn(async () => ({})),
    listDocuments: vi.fn(async () => []),
    listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0, category: "Chapter" }]),
    getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "", author: "", narrative_perspective: "" })),
    getDocumentMentions: vi.fn(async () => ({ mentions: {} })),
    getChapterDocument: vi.fn(async () => ({ content: CONTENT, summary: null })),
    getPovResults: vi.fn(async () => ({ paragraphs: [{ analysed: true, problems }] })),
  };
  mountShell(document.body, { api: api as never, bridge: { openExternal: vi.fn() } as never });
  await settle();
  document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
  await settle();
  if (problems.length > 0) {
    // The remembered problems arrive after several awaits, more than a fixed number of ticks covers on a busy machine.
    await vi.waitFor(() => expect(document.querySelector(".pov-problem")).not.toBeNull());
  }
  const wysiwyg = setContent.mock.contexts[0] as WysiwygView;
  const moveCaret = (offset: number): void => {
    const { state } = wysiwyg.view;
    wysiwyg.view.dispatch(state.tr.setSelection(TextSelection.create(state.doc, 1 + offset)));
  };
  const layout = closeMenu.mock.contexts[0] as AppLayout;
  return { layout, panel: load.mock.contexts[0] as EditPanel, wysiwyg, moveCaret };
}

const hover = (element: Element): boolean => element.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));

const HEAD_HOP_LINE = "Head hop: He cannot know.";

it("logs the explanation when the caret enters the marked sentence, and keeps it when the caret leaves", async () => {
  const { moveCaret } = await openChapter();

  moveCaret(AFTER_QUOTE);
  expect(logged()).toEqual([HEAD_HOP_LINE]);
  expect(lines()).toEqual([]);

  moveCaret(IN_PLAIN_TEXT);
  expect(logged()).toEqual([HEAD_HOP_LINE]);
});

it("logs the explanation once while the caret stays in the sentence, and again when it comes back", async () => {
  const { moveCaret } = await openChapter();

  moveCaret(AFTER_QUOTE);
  moveCaret(AFTER_QUOTE + 1);
  document.querySelector("[data-testid='edit-panel']")!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  expect(logged()).toEqual([HEAD_HOP_LINE]);

  moveCaret(IN_PLAIN_TEXT);
  moveCaret(AFTER_QUOTE);
  expect(logged()).toEqual([HEAD_HOP_LINE, HEAD_HOP_LINE]);
});

it("logs only the gerund when the caret moves onto it within a marked sentence", async () => {
  const { wysiwyg, moveCaret } = await openChapter();
  wysiwyg.setWordNotes(() => [GERUND]);

  moveCaret(AFTER_QUOTE);
  moveCaret(IN_GERUND);
  expect(logged()).toEqual([HEAD_HOP_LINE, "A gerund."]);

  moveCaret(AFTER_QUOTE);
  expect(logged()).toEqual([HEAD_HOP_LINE, "A gerund."]);
});

it("logs the same explanation for each of two marked sentences", async () => {
  const { moveCaret } = await openChapter([{ ...HEAD_HOP, start: 0, end: 7 }, HEAD_HOP]);

  moveCaret(IN_PLAIN_TEXT);
  moveCaret(AFTER_QUOTE);

  expect(logged()).toEqual([HEAD_HOP_LINE, HEAD_HOP_LINE]);
});

it("leaves the speaker of the quote at the caret in the strip, without the explanation", async () => {
  const { moveCaret } = await openChapter();

  moveCaret(IN_GERUND);

  expect(lines()).toEqual(["Spoken by Mary", "Change speaker"]);
  expect(logged()).toEqual([HEAD_HOP_LINE]);
});

it("explains text marked around the caret only once the caret moves", async () => {
  const { panel, moveCaret } = await openChapter([]);
  moveCaret(AFTER_QUOTE);

  panel.setPovProblems(() => [HEAD_HOP]);
  expect(logged()).toEqual([]);

  moveCaret(AFTER_QUOTE + 1);
  expect(logged()).toEqual([HEAD_HOP_LINE]);
});

it("explains the marked text under the pointer in the tooltip only", async () => {
  await openChapter();

  hover(document.querySelector(".pov-problem")!);

  expect(document.querySelector(".note-tooltip:not([hidden])")?.textContent).toBe(HEAD_HOP_LINE);
  expect(lines()).toEqual([]);
  expect(logged()).toEqual([]);
});

it("leaves a reply on show while the caret and the pointer are in a marked sentence", async () => {
  const { layout, moveCaret } = await openChapter();
  layout.showResponse([{ text: "A reply." }]);

  moveCaret(AFTER_QUOTE);
  hover(document.querySelector(".pov-problem")!);

  expect(lines()).toEqual(["A reply."]);
  expect(logged()).toEqual([HEAD_HOP_LINE]);
});

it("logs nothing while text is selected", async () => {
  const { wysiwyg } = await openChapter();

  const { state } = wysiwyg.view;
  wysiwyg.view.dispatch(state.tr.setSelection(TextSelection.create(state.doc, 9, TEXT.length + 1)));

  expect(logged()).toEqual([]);
});

it("logs how to fix the sentence under its explanation", async () => {
  const { moveCaret } = await openChapter([{ ...HEAD_HOP, suggestion: "say what he sees of it" }]);

  moveCaret(AFTER_QUOTE);

  expect(logged()).toEqual([HEAD_HOP_LINE, "Suggestion: say what he sees of it"]);
});

it("shows the explanation and the suggestion in the right-click menu, also after the text is set again", async () => {
  const { wysiwyg } = await openChapter([{ ...HEAD_HOP, suggestion: "say what he sees of it" }]);

  wysiwyg.setContent(wysiwyg.content());
  document.querySelector(".pov-problem")!.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));

  expect(lines()).toEqual(["Head hop: He cannot know.", "Suggestion: say what he sees of it", "Ignore in this sentence"]);
});

it("says nothing of the marks in the raw view", async () => {
  const { panel } = await openChapter();

  panel.setMode("raw");
  document.querySelector("[data-testid='edit-panel']")!.dispatchEvent(new MouseEvent("click", { bubbles: true }));

  expect(lines()).toEqual([]);
  expect(logged()).toEqual([]);
});
