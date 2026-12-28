import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { markdown } from "@codemirror/lang-markdown";
import { defaultHighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { afterEach, describe, expect, it } from "vitest";
import { unbrokenAttributes } from "../src/renderer/layout/rawAttributeWrapping";
import { rawSearchField, setRawSearchWords } from "../src/renderer/layout/rawSearch";

let view: EditorView;

/** The pieces of *doc* that are kept on one row. */
function unbroken(doc: string): string[] {
  view = new EditorView({
    state: EditorState.create({ doc, extensions: [markdown(), syntaxHighlighting(defaultHighlightStyle), rawSearchField, unbrokenAttributes] }),
    parent: document.body,
  });
  return pieces();
}

const pieces = (): string[] => Array.from(view.dom.querySelectorAll(".raw-attribute"), (piece) => piece.textContent!);

afterEach(() => view.destroy());

describe("attributes in the raw editor", () => {
  it("each stay whole, with their name, the space after it and the tag's closing bracket", () => {
    expect(unbroken('<span data-par-id="8f1c-2d3e" data-speakers="0:Karakas;1:Mira Stone">')).toEqual([
      'data-par-id="8f1c-2d3e" ',
      'data-speakers="0:Karakas;1:Mira Stone">',
    ]);
  });

  it("are found in the middle of a line, and when empty", () => {
    expect(unbroken('He saw <span character="Mira Stone">Mira</span> and <span style="">left</span>.')).toEqual([
      'character="Mira Stone">',
      'style="">',
    ]);
  });

  it("leave quoted dialogue to wrap", () => {
    expect(unbroken('"Close the door," he said. x="one two" is not in a tag.')).toEqual([]);
  });

  it("stay in one piece when a search marks a word inside them", () => {
    unbroken('A <span character="Mira Stone">Stone</span> fell.');
    view.dispatch({ effects: setRawSearchWords.of("Stone") });
    expect(pieces()).toEqual(['character="Mira Stone">']);
  });

  it("are found again as the text is edited", () => {
    unbroken("<span>Mira</span>");
    view.dispatch({ changes: { from: 5, insert: ' character="Mira"' } });
    expect(pieces()).toEqual(['character="Mira">']);
  });
});
