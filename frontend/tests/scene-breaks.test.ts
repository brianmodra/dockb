import { describe, expect, it } from "vitest";
import { NodeSelection, TextSelection } from "prosemirror-state";
import { chapterListValues } from "../src/renderer/layout/chapterText";
import {
  WysiwygView,
  chapterBody,
  chapterParagraphs,
  layoutSignatureOf,
} from "../src/renderer/layout/wysiwyg";

const ONE = '<span data-par-id="p1">\nOne.\n</span>';
const TWO = '<span data-par-id="p2">\nTwo.\n</span>';
const WITH_BREAK = `${ONE}\n\n<hr data-scene-id="s-1">\n\n${TWO}`;
const FRONT = "---\nid: c1\ntitle: T\n---\n\n";

function viewOf(buffer: string): WysiwygView {
  const view = new WysiwygView();
  view.setContent(buffer);
  return view;
}

function blocks(view: WysiwygView): string[] {
  const names: string[] = [];
  view.view.state.doc.forEach((node) => {
    names.push(node.type.name === "sceneBreak" ? `break:${node.attrs.sceneId ?? ""}` : node.textContent);
  });
  return names;
}

function typeInto(view: WysiwygView, text: string): void {
  const end = view.view.state.doc.content.size - 1;
  view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, end)).insertText(text));
}

function pressEnter(view: WysiwygView): void {
  const event = new KeyboardEvent("keydown", { key: "Enter" });
  view.view.someProp("handleKeyDown", (handle) => handle(view.view, event));
}

describe("a scene break in the editor", () => {
  it("is shown between the paragraphs it separates", () => {
    expect(blocks(viewOf(WITH_BREAK))).toEqual(["One.", "break:s-1", "Two."]);
  });

  it("is drawn as a separator, not as text", () => {
    const view = viewOf(WITH_BREAK);
    const separator = view.view.dom.querySelector(".scene-break");
    expect(separator).not.toBeNull();
    expect(separator!.getAttribute("contenteditable")).toBe("false");
  });

  it("is saved with its id", () => {
    expect(viewOf(WITH_BREAK).content()).toBe(WITH_BREAK);
  });

  it.each(["---", "***", "___", "* * *", "-----", "____"])("is read from a typed rule %s", (rule) => {
    const view = viewOf(`${ONE}\n\n${rule}\n\n${TWO}`);
    expect(blocks(view)).toEqual(["One.", "break:", "Two."]);
    expect(view.content()).toBe(`${ONE}\n\n---\n\n${TWO}`);
  });

  it("splits a paragraph with a rule line inside it", () => {
    const view = viewOf('<span data-par-id="p1">\nOne.\n---\nLater.\n</span>');
    expect(blocks(view)).toEqual(["One.", "break:", "Later."]);
    expect(view.content()).toBe('<span data-par-id="p1">\nOne.\n</span>\n\n---\n\nLater.');
  });

  it("leaves a saved chapter unchanged", () => {
    const buffer = FRONT + WITH_BREAK;
    const view = viewOf(buffer);
    expect(view.plainContent()).toBe(chapterBody(buffer));
    expect(view.layoutSignature()).toBe(layoutSignatureOf(buffer));
  });

  it("makes the chapter differ from its saved text when one is added", () => {
    const buffer = `${ONE}\n\n${TWO}`;
    const view = viewOf(buffer);
    const afterOne = view.view.state.doc.child(0).nodeSize;
    view.view.dispatch(view.view.state.tr.insert(afterOne, view.view.state.schema.nodes.sceneBreak.create()));
    expect(view.plainContent()).not.toBe(chapterBody(buffer));
  });

  it("can be selected and deleted", () => {
    const view = viewOf(WITH_BREAK);
    const breakPos = view.view.state.doc.child(0).nodeSize;
    view.view.dispatch(view.view.state.tr.setSelection(NodeSelection.create(view.view.state.doc, breakPos)).deleteSelection());
    expect(view.content()).toBe(`${ONE}\n\n${TWO}`);
  });

  it("is passed over when the paragraph before the caret's is wanted", () => {
    const view = viewOf(WITH_BREAK);
    const inTwo = view.view.state.doc.content.size - 2;
    view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, inTwo)));
    expect(view.caretParagraph()).toEqual({ text: "Two.", preceding: "One." });
  });
});

describe("typing a rule and pressing Enter", () => {
  it.each(["---", "***", "___", "* * *", "----", "_____"])("turns a paragraph of only %s into a scene break", (rule) => {
    const view = viewOf(`${ONE}\n\nx`);
    view.view.dispatch(view.view.state.tr.delete(view.view.state.doc.content.size - 2, view.view.state.doc.content.size - 1));
    typeInto(view, rule);
    pressEnter(view);
    expect(blocks(view)).toEqual(["One.", "break:", ""]);
    const { selection, doc } = view.view.state;
    expect(doc.resolve(selection.head).parent).toBe(doc.child(2));
  });

  it.each(["--", "Text ---", "**"])("splits the paragraph as usual after %s", (text) => {
    const view = viewOf(`${ONE}\n\nx`);
    view.view.dispatch(view.view.state.tr.delete(view.view.state.doc.content.size - 2, view.view.state.doc.content.size - 1));
    typeInto(view, text);
    pressEnter(view);
    expect(blocks(view)).toEqual(["One.", text, ""]);
  });
});

describe("a chapter's text outside the editor", () => {
  it("lists no scene break as a paragraph", () => {
    expect(chapterParagraphs(WITH_BREAK).map((paragraph) => paragraph.text)).toEqual(["One.", "Two."]);
  });

  it("counts no words in a scene break", () => {
    expect(chapterListValues(FRONT + WITH_BREAK).word_count).toBe(2);
    expect(chapterListValues(`${FRONT}${ONE}\n\n* * *\n\n${TWO}`).word_count).toBe(2);
  });
});
