import { afterEach, describe, expect, it } from "vitest";
import { TextSelection } from "prosemirror-state";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";
import { rawPointAt, rawPosOf } from "../src/renderer/layout/chapterViewPoints";

afterEach(() => {
  document.body.replaceChildren();
});

const BUFFER = '<span data-par-id="p-1">\nOne.\nTwo.\n</span>\n\n<span data-par-id="p-2">\nThree four.\n</span>';

function select(view: WysiwygView, from: number, to: number): void {
  const doc = view.view.state.doc;
  view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(doc, from, to)));
}

describe("WysiwygView selection points", () => {
  it("names the selection's ends by paragraph id and offset", () => {
    const view = new WysiwygView();
    view.setContent(BUFFER);
    const secondStart = view.view.state.doc.child(0).nodeSize;
    select(view, 2, secondStart + 4);
    const points = view.selectionPoints();
    expect(points.anchor).toEqual({ paragraph_id: "p-1", offset: 1 });
    expect(points.head).toEqual({ paragraph_id: "p-2", offset: 3 });
  });

  it("restores a selection from its points", () => {
    const view = new WysiwygView();
    view.setContent(BUFFER);
    view.restoreSelection({ paragraph_id: "p-2", offset: 6 }, { paragraph_id: "p-1", offset: 2 });
    const selection = view.view.state.selection;
    const secondStart = view.view.state.doc.child(0).nodeSize;
    expect(selection.anchor).toBe(secondStart + 1 + 6);
    expect(selection.head).toBe(1 + 2);
  });

  it("restores into the paragraph even after text before it changed", () => {
    const view = new WysiwygView();
    view.setContent(BUFFER);
    view.restoreSelection({ paragraph_id: "p-2", offset: 2 }, { paragraph_id: "p-2", offset: 2 });
    const before = view.view.state.selection.head;
    view.setContent(BUFFER.replace("One.", "One, two, three."));
    view.restoreSelection({ paragraph_id: "p-2", offset: 2 }, { paragraph_id: "p-2", offset: 2 });
    expect(view.view.state.selection.head).toBe(before + "One, two, three.".length - "One.".length);
  });

  it("keeps an offset past the paragraph's end inside the paragraph", () => {
    const view = new WysiwygView();
    view.setContent(BUFFER);
    view.restoreSelection({ paragraph_id: "p-1", offset: 999 }, { paragraph_id: "p-1", offset: 999 });
    const first = view.view.state.doc.child(0);
    expect(view.view.state.selection.head).toBe(1 + first.content.size);
  });

  it("treats a point in a paragraph with no id as a place in the whole chapter", () => {
    const view = new WysiwygView();
    view.setContent("Plain words.");
    select(view, 3, 3);
    expect(view.selectionPoints().head).toEqual({ paragraph_id: null, offset: 3 });
    select(view, 1, 1);
    view.restoreSelection({ paragraph_id: null, offset: 3 }, { paragraph_id: null, offset: 3 });
    expect(view.view.state.selection.head).toBe(3);
  });

  it("answers false and leaves the selection when a named paragraph is gone", () => {
    const view = new WysiwygView();
    view.setContent(BUFFER);
    select(view, 2, 2);
    expect(view.restoreSelection({ paragraph_id: "gone", offset: 1 }, { paragraph_id: "gone", offset: 1 })).toBe(false);
    expect(view.view.state.selection.head).toBe(2);
  });
});

describe("raw markdown points", () => {
  const secondBody = BUFFER.indexOf("Three");

  it("names a place inside a paragraph span by its id and offset into the span's text", () => {
    expect(rawPointAt(BUFFER, secondBody + 2)).toEqual({ paragraph_id: "p-2", offset: 2 });
  });

  it("finds the place again from the point", () => {
    expect(rawPosOf(BUFFER, { paragraph_id: "p-2", offset: 2 })).toBe(secondBody + 2);
  });

  it("follows the paragraph when text before it changes", () => {
    const longer = BUFFER.replace("One.", "One, two, three.");
    expect(rawPosOf(longer, { paragraph_id: "p-2", offset: 2 })).toBe(longer.indexOf("Three") + 2);
  });

  it("treats a place outside every span as a place in the whole text", () => {
    const text = "Loose line.\n\n" + BUFFER;
    expect(rawPointAt(text, 4)).toEqual({ paragraph_id: null, offset: 4 });
    expect(rawPosOf(text, { paragraph_id: null, offset: 4 })).toBe(4);
  });

  it("keeps an offset inside the span's text and the whole text inside the buffer", () => {
    expect(rawPosOf(BUFFER, { paragraph_id: "p-1", offset: 999 })).toBe(BUFFER.indexOf("\n</span>"));
    expect(rawPosOf(BUFFER, { paragraph_id: null, offset: 99999 })).toBe(BUFFER.length);
  });

  it("answers null for a paragraph that is gone", () => {
    expect(rawPosOf(BUFFER, { paragraph_id: "gone", offset: 1 })).toBeNull();
  });
});
