import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { TextSelection } from "prosemirror-state";

beforeAll(() => {
  for (const proto of [Node.prototype, Element.prototype, HTMLElement.prototype, CharacterData.prototype, Text.prototype, Range.prototype]) {
    (proto as { getClientRects?: () => DOMRectList }).getClientRects ??= () => [] as unknown as DOMRectList;
  }
  (Range.prototype as { getBoundingClientRect?: () => DOMRect }).getBoundingClientRect ??= () =>
    ({ x: 0, y: 0, top: 0, right: 0, bottom: 0, left: 0, width: 0, height: 0 }) as DOMRect;
});

import { WysiwygView, docToString, layoutSignatureOf } from "../src/renderer/layout/wysiwyg";

afterEach(() => {
  document.body.replaceChildren();
});

const QUOTED =
  '<span data-par-id="p1" data-speakers="2:John@e07c">\n' +
  '&quot;<span speaker="Mary" utterance="u-1">Come here,</span>&quot; she said.\n' +
  '&quot;<span speaker="" utterance="u-2">Wait.</span>\n' +
  '<span speaker="" utterance="u-2">Not yet,</span>&quot; he said.\n' +
  "</span>";

function mount(buffer: string): WysiwygView {
  const view = new WysiwygView();
  document.body.append(view.element);
  view.setContent(buffer);
  return view;
}

function caretAt(view: WysiwygView, text: string, offset = 0): void {
  let found = -1;
  view.view.state.doc.descendants((node, pos) => {
    if (found === -1 && node.isText && node.text!.includes(text)) {
      found = pos + node.text!.indexOf(text) + offset;
    }
  });
  view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, found)));
}

describe("speaker marks", () => {
  it("reads a speaker span as a mark and keeps the quote's words as text", () => {
    const view = mount(QUOTED);

    expect(docToString(view.view.state.doc)).toContain('"Come here," she said.');
  });

  it("drops the speaker spans when the chapter is saved", () => {
    const view = mount(QUOTED);

    expect(view.content()).not.toContain("speaker=");
    expect(view.content()).toContain('&quot;Come here,&quot; she said.');
  });

  it("finds the speaker of the quote the caret is in", () => {
    const view = mount(QUOTED);
    caretAt(view, "here", 1);

    expect(view.speakerAtCaret()).toEqual({ title: "Mary", utteranceId: "u-1" });
  });

  it("finds the speaker with the caret just after the quote's last word", () => {
    const view = mount(QUOTED);
    caretAt(view, "here,", 5);

    expect(view.speakerAtCaret()).toEqual({ title: "Mary", utteranceId: "u-1" });
  });

  it("reports an unknown speaker with an empty title", () => {
    const view = mount(QUOTED);
    caretAt(view, "Wait", 1);

    expect(view.speakerAtCaret()).toEqual({ title: "", utteranceId: "u-2" });
  });

  it("finds no speaker outside a quote", () => {
    const view = mount(QUOTED);
    caretAt(view, "she said", 2);

    expect(view.speakerAtCaret()).toBeNull();
  });

  it("joins the spans of one quote across lines into its text", () => {
    const view = mount(QUOTED);

    expect(view.utteranceText("u-2")).toBe("Wait. Not yet,");
    expect(view.utteranceText("u-9")).toBe("");
  });
});

describe("a selected quote", () => {
  it("carries the text of its paragraph that comes before it", () => {
    const view = mount(`<span data-par-id="p0">\nBefore.\n</span>\n\n${QUOTED}`);
    let from = -1;
    view.view.state.doc.descendants((node, pos) => {
      if (node.isText && node.text!.includes("she said")) {
        from = pos + node.text!.indexOf("she said");
      }
    });
    view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, from, from + 3)));

    expect(view.selectionContext()?.precedingText).toBe('"Come here," ');
  });
});

describe("data-speakers", () => {
  it("keeps the paragraph's corrections through a save, after any mentions and before the layout", () => {
    const view = mount(
      '<span data-par-id="p1" data-mentions="Jael" data-speakers="1:Mary@3fa2" data-layout-kind="quoted" data-layout-variant="reading">\nHi.\n</span>',
    );

    expect(view.content()).toContain(
      '<span data-par-id="p1" data-mentions="Jael" data-speakers="1:Mary@3fa2" data-layout-kind="quoted" data-layout-variant="reading">',
    );
  });

  it("sets an ordinal's correction, replacing its old one and keeping the others", () => {
    const view = mount(QUOTED);

    expect(view.setSpeakerEntry("p1", 2, "2:Mary@e07c")).toBe(true);
    expect(view.setSpeakerEntry("p1", 1, "1:John@3fa2")).toBe(true);

    expect(view.content()).toContain('data-speakers="2:Mary@e07c,1:John@3fa2"');
  });

  it("removes an ordinal's correction, and the attribute with the last one", () => {
    const view = mount(QUOTED);

    view.setSpeakerEntry("p1", 2, null);

    expect(view.content()).toContain('<span data-par-id="p1">');
  });

  it("escapes a correction's title", () => {
    const view = mount(QUOTED);

    view.setSpeakerEntry("p1", 1, '1:Mary & "Jo"@3fa2');

    expect(view.content()).toContain('data-speakers="2:John@e07c,1:Mary &amp; &quot;Jo&quot;@3fa2"');
  });

  it("changes the signature the dirty check compares", () => {
    const view = mount(QUOTED);
    const before = view.layoutSignature();

    view.setSpeakerEntry("p1", 1, "1:John@3fa2");

    expect(view.layoutSignature()).not.toBe(before);
    expect(layoutSignatureOf(view.content())).toBe(view.layoutSignature());
  });

  it("refuses an unknown paragraph", () => {
    const view = mount(QUOTED);

    expect(view.setSpeakerEntry("p9", 1, "1:John@3fa2")).toBe(false);
  });

  it("keeps the corrections when the paragraph's layout changes", () => {
    const view = mount(QUOTED);

    view.setLayoutByIds(["p1"], [0], { kind: "quoted", variant: "reading" });

    expect(view.content()).toContain('data-speakers="2:John@e07c"');
  });
});
