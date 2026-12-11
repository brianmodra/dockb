import { describe, expect, it } from "vitest";
import { splitBlock } from "prosemirror-commands";
import { TextSelection } from "prosemirror-state";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";

const THREE_SENTENCES =
  '<span data-par-id="p0">\nBefore.\n</span>\n\n' +
  '<span data-par-id="p1" data-mentions="Jael">\nFirst.\nSecond.\nThird.\n</span>\n\n' +
  '<span data-par-id="p2">\nAfter.\n</span>';

function viewOf(buffer: string): WysiwygView {
  const view = new WysiwygView();
  view.setContent(buffer);
  return view;
}

function positionOf(view: WysiwygView, text: string): number {
  let found = -1;
  view.view.state.doc.descendants((node, pos) => {
    if (found === -1 && node.isText && node.text!.includes(text)) {
      found = pos + node.text!.indexOf(text);
    }
  });
  expect(found).toBeGreaterThan(-1);
  return found;
}

function remove(view: WysiwygView, text: string): void {
  const from = positionOf(view, text);
  view.view.dispatch(view.view.state.tr.delete(from, from + text.length));
}

function wrapped(...lines: string[]): string {
  return THREE_SENTENCES.replace("First.\nSecond.\nThird.", lines.join("\n"));
}

describe("deleting text from a paragraph", () => {
  it("leaves no blank line when the last sentence goes", () => {
    const view = viewOf(THREE_SENTENCES);
    remove(view, "Third.");
    expect(view.content()).toBe(wrapped("First.", "Second."));
  });

  it("leaves no blank line when the first sentence goes", () => {
    const view = viewOf(THREE_SENTENCES);
    remove(view, "First.");
    expect(view.content()).toBe(wrapped("Second.", "Third."));
  });

  it("leaves no blank line when a middle sentence goes", () => {
    const view = viewOf(THREE_SENTENCES);
    remove(view, "Second.");
    expect(view.content()).toBe(wrapped("First.", "Third."));
  });

  it("drops a paragraph whose sentences have all gone", () => {
    const view = viewOf(THREE_SENTENCES);
    remove(view, "First.");
    remove(view, "Second.");
    remove(view, "Third.");
    expect(view.content()).toBe(
      '<span data-par-id="p0">\nBefore.\n</span>\n\n<span data-par-id="p2">\nAfter.\n</span>',
    );
  });

  it("drops an emptied first paragraph", () => {
    const view = viewOf(THREE_SENTENCES);
    remove(view, "Before.");
    expect(view.content().trimStart()).toBe(THREE_SENTENCES.slice(THREE_SENTENCES.indexOf('<span data-par-id="p1"')));
  });

  it("leaves no blank line after a hard break that ends the paragraph", () => {
    const view = viewOf('<span data-par-id="p1">\nFirst.\\\nSecond.\n</span>');
    remove(view, "Second.");
    expect(view.content()).toBe('<span data-par-id="p1">\nFirst.\\\n</span>');
  });

  it("keeps the identity with the text when Enter is pressed at the start of a paragraph", () => {
    const view = viewOf(THREE_SENTENCES);
    const { state } = view.view;
    view.view.dispatch(state.tr.setSelection(TextSelection.create(state.doc, positionOf(view, "After."))));
    splitBlock(view.view.state, view.view.dispatch.bind(view.view));
    expect(view.content()).toBe(THREE_SENTENCES);
  });
});
