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

const stripButton = (label: string): HTMLButtonElement =>
  Array.from(document.querySelectorAll<HTMLButtonElement>(".response-area button")).find((button) => button.textContent === label)!;
const press = (label: string): void => stripButton(label).click();

async function openChapter(problems: PovProblem[] = [HEAD_HOP]) {
  const setContent = vi.spyOn(WysiwygView.prototype, "setContent");
  const closeMenu = vi.spyOn(AppLayout.prototype, "closeMenu");
  const load = vi.spyOn(EditPanel.prototype, "load");
  const known = { problems };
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
    getPovResults: vi.fn(async () => ({ paragraphs: [{ analysed: true, problems: known.problems }] })),
    setPovSentenceIgnored: vi.fn(async () => {
      known.problems = known.problems.map((problem) => ({ ...problem, ignored: true }));
    }),
  };
  mountShell(document.body, { api: api as never, bridge: { openExternal: vi.fn() } as never });
  await settle();
  document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
  await settle();
  const wysiwyg = setContent.mock.contexts[0] as WysiwygView;
  const moveCaret = (offset: number): void => {
    const { state } = wysiwyg.view;
    wysiwyg.view.dispatch(state.tr.setSelection(TextSelection.create(state.doc, 1 + offset)));
  };
  const layout = closeMenu.mock.contexts[0] as AppLayout;
  return { layout, panel: load.mock.contexts[0] as EditPanel, wysiwyg, moveCaret };
}

const hover = (element: Element): boolean => element.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));

it("explains the marked sentence the caret is in until the caret leaves it", async () => {
  const { moveCaret } = await openChapter();

  moveCaret(AFTER_QUOTE);
  expect(lines()).toEqual(["Head hop: He cannot know."]);

  moveCaret(IN_PLAIN_TEXT);
  expect(lines()).toEqual([]);
});

it("explains the gerund the caret is in", async () => {
  const { wysiwyg, moveCaret } = await openChapter([]);
  wysiwyg.setWordNotes(() => [GERUND]);

  moveCaret(IN_GERUND);

  expect(lines()).toEqual(["Spoken by Mary", "Change speaker", "A gerund."]);
});

it("explains the marks at the caret under the speaker of the quote they are in", async () => {
  const { moveCaret } = await openChapter();

  moveCaret(IN_GERUND);
  expect(lines()).toEqual(["Spoken by Mary", "Change speaker", "Head hop: He cannot know."]);

  moveCaret(AFTER_QUOTE);
  expect(lines()).toEqual(["Head hop: He cannot know."]);
});

it("explains text that is marked while the caret is already in it", async () => {
  const { panel, moveCaret } = await openChapter([]);
  moveCaret(AFTER_QUOTE);
  expect(lines()).toEqual([]);

  panel.setPovProblems(() => [HEAD_HOP]);

  expect(lines()).toEqual(["Head hop: He cannot know."]);
});

it("stops explaining a sentence at the caret once it is ignored", async () => {
  const { moveCaret } = await openChapter();
  moveCaret(AFTER_QUOTE);
  const mark = document.querySelector(".pov-problem")!;

  mark.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  press("Ignore in this sentence");
  await settle();

  expect(document.querySelector(".pov-problem")).toBeNull();
  expect(lines()).toEqual([]);
});

it("explains the marked text under the pointer and goes back to the text at the caret", async () => {
  const { moveCaret } = await openChapter();
  moveCaret(IN_PLAIN_TEXT);

  hover(document.querySelector(".pov-problem")!);
  expect(lines()).toEqual(["Head hop: He cannot know."]);

  hover(document.querySelector(".ProseMirror p")!);
  expect(lines()).toEqual([]);
});

it("covers a reply with the explanation while the caret is in the marked sentence", async () => {
  const { layout, moveCaret } = await openChapter();
  layout.showResponse([{ text: "A reply." }]);

  moveCaret(AFTER_QUOTE);
  expect(lines()).toEqual(["Head hop: He cannot know."]);

  moveCaret(IN_PLAIN_TEXT);
  expect(lines()).toEqual(["A reply."]);
});

it("goes back to the explanation at the caret, and then to the reply, after a hover", async () => {
  const { layout, wysiwyg, moveCaret } = await openChapter();
  wysiwyg.setWordNotes(() => [GERUND]);
  layout.showResponse([{ text: "A reply." }]);
  moveCaret(AFTER_QUOTE);

  hover(document.querySelector(".word-note")!);
  expect(lines()).toEqual(["Head hop: He cannot know.", "A gerund."]);
  hover(document.querySelector(".ProseMirror p")!);
  expect(lines()).toEqual(["Head hop: He cannot know."]);

  moveCaret(IN_PLAIN_TEXT);
  expect(lines()).toEqual(["A reply."]);
});

it("shows a reply that arrives while the caret is in a marked sentence, until the caret moves", async () => {
  const { layout, panel, moveCaret } = await openChapter();
  moveCaret(AFTER_QUOTE);

  layout.showResponse([{ text: "A reply." }]);
  panel.setPovProblems(() => [HEAD_HOP]);
  expect(lines()).toEqual(["A reply."]);

  moveCaret(AFTER_QUOTE + 1);
  expect(lines()).toEqual(["Head hop: He cannot know."]);
});

it("leaves a reply on show while text is selected", async () => {
  const { layout, wysiwyg } = await openChapter();
  layout.showResponse([{ text: "A reply." }]);

  const { state } = wysiwyg.view;
  wysiwyg.view.dispatch(state.tr.setSelection(TextSelection.create(state.doc, 9, TEXT.length + 1)));

  expect(lines()).toEqual(["A reply."]);
});

it("leaves the spinner alone", async () => {
  const { layout, moveCaret } = await openChapter();
  layout.beginResponse();
  const spinner = lines();

  moveCaret(AFTER_QUOTE);

  expect(lines()).toEqual(spinner);
});

it("offers the suggestions only on a right-click, and replaces the sentence with the one chosen", async () => {
  const { wysiwyg, moveCaret } = await openChapter([{ ...HEAD_HOP, suggested: ["She left.", "Out she went."] }]);
  const explained = ["Head hop: He cannot know."];
  const [, ...otherParagraphs] = wysiwyg.paragraphTexts();
  moveCaret(AFTER_QUOTE);
  expect(lines()).toEqual(explained);
  moveCaret(IN_PLAIN_TEXT);
  const mark = document.querySelector(".pov-problem")!;
  hover(mark);
  expect(lines()).toEqual(explained);

  mark.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  expect(lines()).toEqual([
    ...explained,
    "Replace the sentence with:",
    "She left.",
    "Out she went.",
    "Ignore in this sentence",
  ]);
  press("Out she went.");

  expect(wysiwyg.paragraphTexts()).toEqual(["He ran. Out she went.", ...otherParagraphs]);
  expect(document.querySelector(".pov-problem")).toBeNull();
  expect(lines()).toEqual([]);
});

it("leaves a sentence alone that changed while its menu was open, and says so", async () => {
  const { wysiwyg } = await openChapter([{ ...HEAD_HOP, suggested: ["She left."] }]);
  document.querySelector(".pov-problem")!.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  const button = stripButton("She left.");

  wysiwyg.view.dispatch(wysiwyg.view.state.tr.insertText("x", 12));
  const changed = wysiwyg.paragraphTexts();
  button.click();

  expect(wysiwyg.paragraphTexts()).toEqual(changed);
  expect(document.body.textContent).toContain("it was not replaced");
});

it("says nothing of the marks in the raw view", async () => {
  const { panel, moveCaret } = await openChapter();
  moveCaret(AFTER_QUOTE);

  panel.setMode("raw");
  document.querySelector("[data-testid='edit-panel']")!.dispatchEvent(new MouseEvent("click", { bubbles: true }));

  expect(lines()).toEqual([]);
});
