import { afterEach, describe, expect, it, vi } from "vitest";
import { TextSelection } from "prosemirror-state";
import type { DocumentContentResponse } from "../src/renderer/api/types";
import { EditPanel, type EditPanelApi } from "../src/renderer/layout/editPanel";
import { ChapterViewStore } from "../src/renderer/state/chapterViewStore";

const CHAPTERS: Record<string, string> = {
  c1: '<span data-par-id="p-1">\nOne two three.\n</span>\n\n<span data-par-id="p-2">\nFour five six.\n</span>',
  c2: '<span data-par-id="q-1">\nOther chapter.\n</span>',
};

function fakeApi(): EditPanelApi {
  return {
    getChapterDocument: vi.fn(async (id: string): Promise<DocumentContentResponse> => ({ content: CHAPTERS[id], summary: null })),
    saveChapterDocument: vi.fn(async (_id: string, content: string): Promise<DocumentContentResponse> => ({ content, summary: null })),
  };
}

function memoryStorage(): Pick<Storage, "getItem" | "setItem"> {
  const items = new Map<string, string>();
  return { getItem: (key) => items.get(key) ?? null, setItem: (key, value) => void items.set(key, value) };
}

async function panelWithStore(): Promise<{ panel: EditPanel; store: ChapterViewStore }> {
  const store = new ChapterViewStore({ storage: memoryStorage(), user: "u1" });
  const panel = new EditPanel({ api: fakeApi() });
  panel.viewStore = store;
  document.body.append(panel.element);
  await panel.open("c1");
  return { panel, store };
}

function wysiwygSelect(panel: EditPanel, from: number, to: number): void {
  const inner = (panel as unknown as { wysiwyg: { view: import("prosemirror-view").EditorView } }).wysiwyg.view;
  inner.dispatch(inner.state.tr.setSelection(TextSelection.create(inner.state.doc, from, to)));
}

function wysiwygSelection(panel: EditPanel): { anchor: number; head: number } {
  const inner = (panel as unknown as { wysiwyg: { view: import("prosemirror-view").EditorView } }).wysiwyg.view;
  return { anchor: inner.state.selection.anchor, head: inner.state.selection.head };
}

function rawView(panel: EditPanel): import("@codemirror/view").EditorView {
  return (panel as unknown as { view: import("@codemirror/view").EditorView }).view;
}

afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("EditPanel remembered position", () => {
  it("brings back a chapter's selection when it is opened again", async () => {
    const { panel } = await panelWithStore();
    const secondStart = 16;
    wysiwygSelect(panel, 3, secondStart + 4);
    const before = wysiwygSelection(panel);

    await panel.open("c2");
    await panel.open("c1");

    expect(wysiwygSelection(panel)).toEqual(before);
  });

  it("remembers the view when the chapter is saved", async () => {
    const { panel, store } = await panelWithStore();
    wysiwygSelect(panel, 3, 5);
    await panel.save();
    expect(store.get("c1")?.head).toEqual({ paragraph_id: "p-1", offset: 4 });
  });

  it("remembers the view a short while after the cursor stops moving", async () => {
    const { panel, store } = await panelWithStore();
    vi.useFakeTimers();
    wysiwygSelect(panel, 3, 3);
    expect(store.get("c1")).toBeNull();
    vi.advanceTimersByTime(2000);
    expect(store.get("c1")?.head).toEqual({ paragraph_id: "p-1", offset: 2 });
  });

  it("does not mark the chapter unsaved when the cursor moves", async () => {
    const { panel } = await panelWithStore();
    wysiwygSelect(panel, 3, 7);
    panel.rememberView();
    expect(panel.isDirty()).toBe(false);
  });

  it("brings back a raw markdown selection", async () => {
    const { panel } = await panelWithStore();
    panel.setMode("raw");
    const text = CHAPTERS.c1;
    const from = text.indexOf("Four") + 1;
    rawView(panel).dispatch({ selection: { anchor: from, head: from + 3 } });

    await panel.open("c2");
    await panel.open("c1");

    const selection = rawView(panel).state.selection.main;
    expect([selection.anchor, selection.head]).toEqual([from, from + 3]);
  });

  it("leaves a jump to a chosen sentence in place of the remembered position", async () => {
    const { panel } = await panelWithStore();
    wysiwygSelect(panel, 3, 3);
    await panel.open("c2");
    const frames: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => {
      frames.push(callback);
      return frames.length;
    });
    const focus = vi.spyOn(panel, "focus");
    await panel.open("c1");
    panel.selectSentences("p-2", null);
    frames.forEach((callback) => callback(0));
    expect(focus).not.toHaveBeenCalled();
    expect(wysiwygSelection(panel).anchor).toBeGreaterThan(16);
  });

  it("goes to a paragraph with the caret at its start and nothing selected, in place of the remembered position", async () => {
    const { panel } = await panelWithStore();
    wysiwygSelect(panel, 3, 5);
    await panel.open("c2");
    await panel.open("c1");
    panel.goToParagraph("p-2");

    const { anchor, head } = wysiwygSelection(panel);
    expect(anchor).toBe(head);
    expect(panel.proofreadingParagraph()).toMatchObject({ paragraphId: "p-2", contentStart: head });

    panel.goToParagraph("gone");
    expect(panel.proofreadingParagraph()?.paragraphIndex).toBe(0);

    panel.setMode("raw");
    panel.goToParagraph("p-2");
    expect(panel.proofreadingParagraph()?.paragraphId).toBe("p-2");
  });

  it("works without a store", async () => {
    const panel = new EditPanel({ api: fakeApi() });
    document.body.append(panel.element);
    await panel.open("c1");
    wysiwygSelect(panel, 3, 3);
    await panel.open("c2");
    expect(() => panel.rememberView()).not.toThrow();
  });
});
