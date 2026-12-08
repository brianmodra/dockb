import { TextSelection } from "prosemirror-state";
import type { EditorView } from "prosemirror-view";
import { afterEach, expect, it, vi } from "vitest";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";
import { mountShell } from "../src/renderer/main";

const UNMARKED_QUOTE =
  '---\nid: c1\ntitle: Opening 1\ncategory: Chapter\n---\n\n<span data-par-id="p1">\n&quot;Come here,&quot; she said.\n</span>\n';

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

function press(label: string, within: string): void {
  Array.from(document.querySelectorAll<HTMLButtonElement>(within))
    .find((candidate) => candidate.textContent === label)!
    .click();
}

function strip(): string {
  return document.querySelector(".response-area")?.textContent ?? "";
}

async function openChapter(content: string) {
  const setContent = vi.spyOn(WysiwygView.prototype, "setContent");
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
    getChapterDocument: vi.fn(async () => ({ content, summary: null })),
    saveChapterDocument: vi.fn(async () => ({ content, summary: null })),
    matchCharacter: vi.fn(async () => ({ id: "k1", title: "Mary" })),
    listParagraphUtterances: vi.fn(async () => [
      {
        id: "u-1",
        paragraph_id: "p1",
        ordinal: 1,
        text: "Come here,",
        text_hash: "3fa2",
        speaker: null,
        superseded_manual: null,
        other_verdicts: [],
        disputed: false,
        dispute_reason: null,
      },
    ]),
  };
  mountShell(document.body, { api: api as never, bridge: { openExternal: vi.fn() } as never });
  await settle();
  document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
  await settle();
  const wysiwyg = setContent.mock.contexts[0] as WysiwygView;
  const editor = wysiwyg.view;
  return { api, wysiwyg, editor };
}

it("gives a selected quote without a speaker mark its speaker, and notes it until the caret moves", async () => {
  const { api, wysiwyg, editor } = await openChapter(UNMARKED_QUOTE);
  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, 1, 1 + '"Come here,"'.length)));
  document
    .querySelector("[data-testid='edit-wysiwyg']")!
    .dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));

  press("Dialogue", ".response-area button");
  await settle();
  document.querySelector<HTMLInputElement>("[data-testid='speaker-input']")!.value = "mary";
  press("Apply", "[data-testid='modal-button']");
  await settle();

  expect(api.listParagraphUtterances).toHaveBeenCalledWith("p1");
  expect(wysiwyg.content()).toContain('data-speakers="1:Mary@3fa2"');
  expect(strip()).toContain("Spoken by Mary — correction saved with the chapter");

  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, 16)));
  expect(strip()).not.toContain("Spoken by Mary");
});

const MARKED_QUOTE = UNMARKED_QUOTE.replace("Come here,", '<span speaker="Mary" utterance="u-1">Come here,</span>');

function moveCaret(editor: EditorView, position: number): void {
  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, position)));
}

it("names the speaker again when the writer returns to the quote after a menu took the note's place", async () => {
  const { editor } = await openChapter(MARKED_QUOTE);
  moveCaret(editor, 4);
  expect(strip()).toContain("Spoken by Mary");

  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, 4, 6)));
  const host = document.querySelector("[data-testid='edit-wysiwyg']")!;
  host.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  expect(strip()).toContain("What do you want to do");
  moveCaret(editor, 5);

  expect(strip()).toContain("Spoken by Mary");
});

it("names the speaker again on a click that leaves the caret where it was", async () => {
  const { editor } = await openChapter(MARKED_QUOTE);
  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, 4, 6)));
  const host = document.querySelector("[data-testid='edit-wysiwyg']")!;
  host.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  press("Italic", ".response-area button");
  expect(strip()).not.toContain("Spoken by Mary");

  host.dispatchEvent(new MouseEvent("click", { bubbles: true }));

  expect(strip()).toContain("Spoken by Mary");
});

it("names the speaker again when the writer returns to the quote after a save", async () => {
  const { editor } = await openChapter(MARKED_QUOTE);
  moveCaret(editor, 4);

  document.querySelector<HTMLElement>("[data-testid='save-button']")!.click();
  await settle();
  expect(strip()).not.toContain("Spoken by Mary");
  moveCaret(editor, 4);

  expect(strip()).toContain("Spoken by Mary");
});
