import { undo } from "prosemirror-history";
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

function verdict(title: string, method: string) {
  return { character_id: `c-${title}`, title, method, confidence: 1 };
}

async function openChapter(content: string, speaker: ReturnType<typeof verdict> | null = null, dialogueQuotes = "double") {
  const record = {
    id: "u-1",
    paragraph_id: "p1",
    ordinal: 1,
    text: "Come here,",
    text_hash: "3fa2",
    speaker,
    superseded_manual: null,
    other_verdicts: [],
    disputed: false,
    dispute_reason: null,
  };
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
    getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "", author: "", narrative_perspective: "", dialogue_quotes: dialogueQuotes })),
    getDocumentMentions: vi.fn(async () => ({ mentions: {} })),
    getChapterDocument: vi.fn(async () => ({ content, summary: null })),
    saveChapterDocument: vi.fn(async () => ({ content, summary: null })),
    matchCharacter: vi.fn(async () => ({ id: "k1", title: "Mary" })),
    listParagraphUtterances: vi.fn(async () => [record]),
    getUtterance: vi.fn(async () => record),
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

  press("Dialogue", ".format-popup button");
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

it("finds the quote around selected words in the kind of quote the open document uses", async () => {
  const { wysiwyg, editor } = await openChapter(UNMARKED_QUOTE.replaceAll("&quot;", "'"), null, "single");
  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, 7, 11)));
  document
    .querySelector("[data-testid='edit-wysiwyg']")!
    .dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));

  press("Dialogue", ".format-popup button");
  await settle();
  document.querySelector<HTMLInputElement>("[data-testid='speaker-input']")!.value = "mary";
  press("Apply", "[data-testid='modal-button']");
  await settle();

  expect(wysiwyg.content()).toContain('data-speakers="1:Mary@3fa2"');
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
  expect(document.querySelector<HTMLElement>(".format-popup")!.hidden).toBe(false);
  moveCaret(editor, 5);

  expect(strip()).toContain("Spoken by Mary");
});

it("keeps naming the speaker while the formatting popup formats words of the quote", async () => {
  const { editor } = await openChapter(MARKED_QUOTE);
  moveCaret(editor, 4);
  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, 4, 6)));
  const host = document.querySelector("[data-testid='edit-wysiwyg']")!;
  host.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  press("Italic (^I)", ".format-popup button");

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

function dialogLines(): string[] {
  return Array.from(document.querySelectorAll("[data-testid='speaker-line']")).map((line) => line.textContent ?? "");
}

function dialogButtons(): string[] {
  return Array.from(document.querySelectorAll("[data-testid='modal-button']")).map((button) => button.textContent ?? "");
}

function characterBox(): HTMLInputElement {
  return document.querySelector<HTMLInputElement>("[data-testid='speaker-input']")!;
}

async function openDialogFromNote(): Promise<void> {
  press("Change speaker", ".response-area button");
  await settle();
}

async function choose(label: string): Promise<void> {
  press(label, "[data-testid='modal-button']");
  await settle();
}

const JOHNS_QUOTE = MARKED_QUOTE.replace('speaker="Mary"', 'speaker="John"');
const JOHNS_CORRECTED_QUOTE = JOHNS_QUOTE.replace('data-par-id="p1"', 'data-par-id="p1" data-speakers="1:John@3fa2"');

it("opens the dialog again on the unsaved speaker, even after the caret has left the quote", async () => {
  const { editor } = await openChapter(JOHNS_QUOTE, verdict("John", "model"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  expect(characterBox().value).toBe("John");
  characterBox().value = "mary";
  await choose("Apply");
  moveCaret(editor, 18);
  moveCaret(editor, 4);

  await openDialogFromNote();

  expect(characterBox().value).toBe("Mary");
  expect(dialogLines()).toEqual(["Spoken by Mary — correction saved with the chapter"]);
  expect(dialogButtons()).toEqual(["Cancel", "Use automatic", "Not dialogue", "Unknown", "Apply"]);
});

it("opens the selected quote's dialog on its unsaved speaker", async () => {
  const { editor } = await openChapter(JOHNS_QUOTE, verdict("John", "model"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  characterBox().value = "mary";
  await choose("Apply");

  editor.dispatch(editor.state.tr.setSelection(TextSelection.create(editor.state.doc, 1, 1 + '"Come here,"'.length)));
  document
    .querySelector("[data-testid='edit-wysiwyg']")!
    .dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  press("Dialogue", ".format-popup button");
  await settle();

  expect(characterBox().value).toBe("Mary");
});

it("opens the dialog again on an unsaved Not dialogue", async () => {
  const { editor } = await openChapter(JOHNS_QUOTE, verdict("John", "model"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  await choose("Not dialogue");

  await openDialogFromNote();

  expect(characterBox().value).toBe("");
  expect(dialogLines()).toEqual(["Not dialogue — correction saved with the chapter"]);
  expect(dialogButtons()).toEqual(["Cancel", "Use automatic", "Unknown", "Apply"]);
});

it("opens the dialog again on an unsaved Unknown", async () => {
  const { editor } = await openChapter(JOHNS_QUOTE, verdict("John", "model"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  await choose("Unknown");

  await openDialogFromNote();

  expect(characterBox().value).toBe("");
  expect(dialogLines()).toEqual(["Unknown speaker — correction saved with the chapter"]);
  expect(dialogButtons()).toEqual(["Cancel", "Use automatic", "Not dialogue", "Apply"]);
});

it("opens the dialog again on an unsaved Use automatic", async () => {
  const { editor } = await openChapter(JOHNS_CORRECTED_QUOTE, verdict("John", "manual"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  expect(dialogLines()).toEqual(["Spoken by John — chosen by author"]);
  await choose("Use automatic");

  await openDialogFromNote();

  expect(characterBox().value).toBe("");
  expect(dialogLines()).toEqual(["Automatic speaker after the chapter is saved"]);
  expect(dialogButtons()).toEqual(["Cancel", "Not dialogue", "Unknown", "Apply"]);
});

it("shows the server's speaker for a correction that is already saved", async () => {
  const { api, editor } = await openChapter(JOHNS_QUOTE, verdict("John", "model"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  characterBox().value = "mary";
  await choose("Apply");
  const saved = JOHNS_QUOTE.replace('data-par-id="p1"', 'data-par-id="p1" data-speakers="1:Mary@3fa2"');
  api.saveChapterDocument.mockResolvedValue({ content: saved, summary: null });
  document.querySelector<HTMLElement>("[data-testid='save-button']")!.click();
  await settle();
  moveCaret(editor, 4);

  await openDialogFromNote();

  expect(dialogLines()).toEqual(["Spoken by John — chosen by model"]);
});

it.each([
  ["Apply", "Spoken by Mary — correction saved with the chapter"],
  ["Not dialogue", "Not dialogue — correction saved with the chapter"],
  ["Unknown", "Unknown speaker — correction saved with the chapter"],
  ["Use automatic", "Automatic speaker after the chapter is saved"],
])("notes an unsaved %s again when the caret returns to the quote", async (label, note) => {
  const { editor } = await openChapter(JOHNS_CORRECTED_QUOTE, verdict("John", "manual"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  characterBox().value = "mary";
  await choose(label);
  moveCaret(editor, 18);
  expect(strip()).not.toContain(note);

  moveCaret(editor, 4);

  expect(strip()).toContain(note);
});

it("notes the mark's speaker again once the unsaved choice is undone", async () => {
  const { editor } = await openChapter(JOHNS_QUOTE, verdict("John", "model"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  characterBox().value = "mary";
  await choose("Apply");

  undo(editor.state, editor.dispatch);
  moveCaret(editor, 5);

  expect(strip()).toContain("Spoken by John");
  expect(strip()).not.toContain("correction saved with the chapter");
});

it("notes the mark's speaker once the choice is saved", async () => {
  const { api, editor } = await openChapter(JOHNS_QUOTE, verdict("John", "model"));
  moveCaret(editor, 4);
  await openDialogFromNote();
  characterBox().value = "mary";
  await choose("Apply");
  const saved = MARKED_QUOTE.replace('data-par-id="p1"', 'data-par-id="p1" data-speakers="1:Mary@3fa2"');
  api.saveChapterDocument.mockResolvedValue({ content: saved, summary: null });
  document.querySelector<HTMLElement>("[data-testid='save-button']")!.click();
  await settle();

  moveCaret(editor, 4);

  expect(strip()).toContain("Spoken by Mary");
  expect(strip()).not.toContain("correction saved with the chapter");
});
