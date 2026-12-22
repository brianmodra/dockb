import { TextSelection } from "prosemirror-state";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DocumentContentResponse } from "../src/renderer/api/types";
import { EditPanel } from "../src/renderer/layout/editPanel";
import { rawCaretPlace, rawPosOfPlace, scrollTopKeepingCaretAt } from "../src/renderer/layout/modeSwitchCaret";
import type { WysiwygView } from "../src/renderer/layout/wysiwyg";

const FRONT = "---\nid: c1\ntitle: Opening 1\ncategory: Chapter\n---\n\n";
const FIRST = '<span data-par-id="p1">\nEd woke.\nHe said &quot;run&quot; twice.\n</span>';
const SECOND = '<span data-par-id="p2">\nShe <span style="font-weight: bold">hid</span> here.\\\nThen left.\n</span>';
const BUFFER = `${FRONT}${FIRST}\n\n${SECOND}\n`;

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("a caret carried between the raw and WYSIWYG views", () => {
  it("counts the characters the WYSIWYG view shows, past markup, entities and a hidden backslash", () => {
    expect(rawCaretPlace(BUFFER, BUFFER.indexOf("twice"))).toEqual({
      paragraphId: "p1",
      paragraphIndex: 0,
      offset: 'Ed woke. He said "run" '.length,
    });
    expect(rawCaretPlace(BUFFER, BUFFER.indexOf("Then"))).toEqual({
      paragraphId: "p2",
      paragraphIndex: 1,
      offset: "She hid here.\n".length,
    });
  });

  it("finds the raw position again from the paragraph and the shown characters", () => {
    for (const words of ["twice", "run", "hid", "here", "Then", "Ed"]) {
      const head = BUFFER.indexOf(words);
      expect(rawPosOfPlace(BUFFER, rawCaretPlace(BUFFER, head))).toBe(head);
    }
  });

  it("finds a paragraph without an id by its place in the chapter", () => {
    const buffer = `${FRONT}First one.\n\nSecond one.\n`;

    expect(rawPosOfPlace(buffer, { paragraphId: "gone", paragraphIndex: 1, offset: 7 })).toBe(buffer.lastIndexOf("one."));
  });

  it("puts a caret in the front matter at the start of the text", () => {
    expect(rawCaretPlace(BUFFER, 5)).toEqual({ paragraphId: null, paragraphIndex: 0, offset: 0 });
  });

  it("scrolls so the caret sits as far down the view as it did, kept inside the view", () => {
    const view = { scrollTop: 1000, viewportTop: 50, clientHeight: 400 };

    expect(scrollTopKeepingCaretAt({ ...view, caretTop: 850 }, 0.25)).toBe(1700);
    expect(scrollTopKeepingCaretAt({ ...view, caretTop: 850 }, 3)).toBe(1000 + 800 - 0.9 * 400);
    expect(scrollTopKeepingCaretAt({ ...view, caretTop: 850 }, -1)).toBe(1000 + 800 - 0.1 * 400);
  });
});

describe("EditPanel switching modes", () => {
  async function opened(): Promise<{ panel: EditPanel; wysiwyg: WysiwygView }> {
    const content: DocumentContentResponse = { content: BUFFER, summary: null };
    const panel = new EditPanel({
      api: {
        getChapterDocument: async () => content,
        saveChapterDocument: async (_id: string, saved: string) => ({ content: saved, summary: null }),
      },
    });
    document.body.append(panel.element);
    await panel.load("c1");
    return { panel, wysiwyg: (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg };
  }
  const rawView = (panel: EditPanel) => (panel as unknown as { view: import("@codemirror/view").EditorView }).view;
  const afterWysiwygCaret = (wysiwyg: WysiwygView): string => {
    const { state } = wysiwyg.view;
    return state.doc.textBetween(state.selection.head, Math.min(state.selection.head + 5, state.doc.content.size), " ", "\n");
  };

  it("puts the WYSIWYG caret where the raw caret was", async () => {
    const { panel, wysiwyg } = await opened();
    panel.setMode("raw");
    rawView(panel).dispatch({ selection: { anchor: rawView(panel).state.doc.toString().indexOf("Then") } });

    panel.setMode("wysiwyg");

    expect(afterWysiwygCaret(wysiwyg)).toBe("Then ");
  });

  it("puts the raw caret where the WYSIWYG caret was", async () => {
    const { panel, wysiwyg } = await opened();
    const text = wysiwyg.view.state.doc.textBetween(0, wysiwyg.view.state.doc.content.size, "\0", "\n");
    const at = text.indexOf("twice");
    wysiwyg.view.dispatch(wysiwyg.view.state.tr.setSelection(TextSelection.create(wysiwyg.view.state.doc, at + 1)));

    panel.setMode("raw");

    const raw = rawView(panel).state;
    expect(raw.doc.toString().slice(raw.selection.main.head).startsWith("twice")).toBe(true);
  });
});
