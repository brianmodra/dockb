import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { TextSelection } from "prosemirror-state";

beforeAll(() => {
  // jsdom omits getClientRects; ProseMirror needs it to scroll to the selection.
  for (const proto of [
    Node.prototype,
    Element.prototype,
    HTMLElement.prototype,
    CharacterData.prototype,
    Text.prototype,
    Range.prototype,
  ]) {
    (proto as { getClientRects?: () => DOMRectList }).getClientRects ??= () =>
      [] as unknown as DOMRectList;
  }
  (Range.prototype as { getBoundingClientRect?: () => DOMRect }).getBoundingClientRect ??= () =>
    ({ x: 0, y: 0, top: 0, right: 0, bottom: 0, left: 0, width: 0, height: 0 }) as DOMRect;
});
import {
  WysiwygView,
  bufferToDoc,
  bufferToDocWithIds,
  chapterBody,
  docToCanonical,
  docToString,
  findHeadingLines,
  layoutSignatureOf,
} from "../src/renderer/layout/wysiwyg";
import MarkdownIt from "markdown-it";

const md = new MarkdownIt();

function select(view: WysiwygView, from: number, to: number): void {
  const doc = view.view.state.doc;
  view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(doc, from, to)));
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("WysiwygView buffer model", () => {
  it("preserves the buffer byte-for-byte through the paragraph-per-line doc", () => {
    const buffer = "# Act I\n\nChapter text.\n\nNext paragraph.";
    const doc = bufferToDoc(buffer);
    const rendered = docToString(doc);
    expect(rendered).toBe(buffer);
  });

  it("keeps blank lines (empty paragraphs) in the round trip", () => {
    const buffer = "a\n\n\nb";
    expect(docToString(bufferToDoc(buffer))).toBe(buffer);
  });

  it("groups consecutive sentence lines into a single paragraph", () => {
    const doc = bufferToDoc("one\ntwo\nthree") as { childCount: number };
    expect(doc.childCount).toBe(1);
  });

  it("uses a flat doc with no heading semantics", () => {
    const doc = bufferToDoc("# Head");
    expect((doc as { type: { name: string } }).type.name).toBe("doc");
    expect((doc as { childCount: number }).childCount).toBe(1);
  });

  it("parses with paragraph nodes holding raw line text", () => {
    const doc = bufferToDoc("# H1");
    const first = (doc as { child: (i: number) => { type: { name: string }; textContent: string } }).child(
      0,
    );
    expect(first.type.name).toBe("paragraph");
    expect(first.textContent).toBe("# H1");
  });

  it("joins a paragraph's sentence lines with a single space", () => {
    const doc = bufferToDoc("one\ntwo");
    const first = (doc as { child: (i: number) => { type: { name: string }; textContent: string } }).child(
      0,
    );
    expect(first.type.name).toBe("paragraph");
    expect(first.textContent).toBe("one two");
  });

  it("keeps paragraphs separated by a blank line without an empty paragraph", () => {
    const doc = bufferToDoc("a\n\nb") as { childCount: number };
    expect(doc.childCount).toBe(2);
  });

  it("turns a trailing backslash into a hard line break and hides the escape", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("Line one.\\\nLine two.");

    expect(view.content()).toBe("Line one.\\\nLine two.");
    expect(view.element.querySelector("br")).not.toBeNull();
    expect(view.element.textContent).not.toContain("\\");
  });

  it("splits escaped lines inside a paragraph without empty paragraph blocks", () => {
    const doc = bufferToDoc("first\\\nsecond");
    const first = (doc as { child: (i: number) => { type: { name: string } } }).child(0);
    expect(first.type.name).toBe("paragraph");
    const firstNode = first as unknown as { forEach: (fn: (n: { type: { name: string }; textContent?: string }) => void) => void };
    const names: string[] = [];
    firstNode.forEach((n) => names.push(n.type.name));
    expect(names).toEqual(["text", "hardBreak", "text"]);
  });

  it("renders a blank-line paragraph delimiter as a single newline gap", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("One.\n\nTwo.");

    const paragraphs = [...view.element.querySelectorAll("p")];
    expect(paragraphs).toHaveLength(2);
    expect(paragraphs.map((p) => p.textContent)).toEqual(["One.", "Two."]);
    expect(view.content()).toBe("One.\n\nTwo.");
  });
});

describe("chapterBody (canonical file → visible body)", () => {
  it("strips the front-matter block", () => {
    const buffer = [
      "---",
      "id: c1",
      "title: Opening 1",
      "---",
      "",
      "Body text.",
    ].join("\n");
    expect(chapterBody(buffer)).toBe("Body text.");
  });

  it("leaves a buffer without front matter untouched", () => {
    expect(chapterBody("# Head\n\nBody.")).toBe("# Head\n\nBody.");
  });

  it("removes paragraph span tags and their own lines", () => {
    const buffer = [
      '<span data-par-id="p-1">',
      "First paragraph line.",
      "Second line.",
      "</span>",
      "",
      '<span data-par-id="p-2">',
      "Next paragraph.",
      "</span>",
    ].join("\n");
    expect(chapterBody(buffer)).toBe("First paragraph line.\nSecond line.\n\nNext paragraph.");
  });

  it("strips inline span tags and unescapes entities", () => {
    const buffer = 'A <span data-par-id="p-1">Tom &amp; Jerry said &quot;hi&quot;</span>.';
    expect(chapterBody(buffer)).toBe('A Tom & Jerry said "hi".');
  });
});

describe("markdown-it heading detection", () => {
  it("marks heading lines and skips plain, fence, and list lines", () => {
    const buffer = [
      "# Title",
      "",
      "Body.",
      "",
      "## Sub",
      "",
      "```",
      "# not a heading",
      "```",
      "* Item",
    ].join("\n");
    const headings = findHeadingLines(buffer, md);
    expect(headings.has(0)).toBe(true);
    expect(headings.has(4)).toBe(true);
    expect(headings.has(2)).toBe(false);
    expect(headings.has(7)).toBe(false);
    expect(headings.has(9)).toBe(false);
  });
});

describe("WysiwygView", () => {
  it("renders into its element and exposes the buffer", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("hello\nworld");

    expect(view.content()).toBe("hello\nworld");
    expect(view.element.querySelector("p")?.textContent).toBe("hello world");
  });

  it("does not fire onChange for programmatic setContent", () => {
    const onChange = vi.fn();
    const view = new WysiwygView({ onChange });
    document.body.append(view.element);
    view.setContent("one");
    view.setContent("two");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("fires onChange with the edited buffer when the user types", () => {
    const onChange = vi.fn();
    const view = new WysiwygView({ onChange });
    document.body.append(view.element);
    view.setContent("a\nb");

    const tr = view.view.state.tr;
    tr.insertText("X", 4);
    view.view.dispatch(tr);

    expect(onChange).toHaveBeenCalledWith("a\nbX");
    expect(view.content()).toBe("a\nbX");
  });

  it("styling marks heading paragraphs through markdown-it decorations", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("# Title\n\nBody.");

    const heading = view.element.querySelector<HTMLElement>(".prose-heading");
    expect(heading?.textContent).toBe("# Title");
  });

  it("decorates a heading that starts a paragraph even when followed by body lines", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("# One\nBody.\n\n## Two");

    const headings = [...view.element.querySelectorAll<HTMLElement>(".prose-heading")];
    expect(headings.map((h) => h.textContent)).toEqual(["# One Body.", "## Two"]);
  });

  it("renders the file's body without front matter or span markup", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    const file = [
      "---",
      "id: c1",
      "title: Opening 1",
      "---",
      "",
      '<span data-par-id="p-1">',
      "Chapter text.",
      "</span>",
    ].join("\n");
    view.setContent(file);

    expect(view.content()).toBe(file);
    expect(view.element.textContent).not.toContain("<span");
    expect(view.element.textContent).not.toContain("title:");
    expect(view.element.querySelector("p")?.textContent).toBe("Chapter text.");
  });

  it("plain Enter splits the paragraph into two", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("one\ntwo");
    const pm = view.element.querySelector(".ProseMirror") as HTMLElement;
    pm.focus();
    view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, 3)));

    pm.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));

    expect(view.content()).toBe("on\n\ne\ntwo");
    expect(view.element.querySelectorAll("p")).toHaveLength(2);
  });

  it("Shift-Enter inserts a hard line break inside the paragraph", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("one\ntwo");
    const pm = view.element.querySelector(".ProseMirror") as HTMLElement;
    pm.focus();
    view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, 3)));

    pm.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", shiftKey: true, bubbles: true, cancelable: true }),
    );

    expect(view.content()).toBe("on\\\ne\ntwo");
    expect(view.element.querySelector("p")).not.toBeNull();
    expect(pm.querySelector("br")).not.toBeNull();
  });

  it("opens the selection menu instead of splitting when Enter is pressed with a selection", () => {
    const onEnterSelection = vi.fn();
    const onEnterDiagnostic = vi.fn();
    const view = new WysiwygView({ onEnterSelection, onEnterDiagnostic });
    document.body.append(view.element);
    view.setContent("one\ntwo");
    const pm = view.element.querySelector(".ProseMirror") as HTMLElement;
    pm.focus();
    select(view, 1, 4);

    pm.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));

    expect(onEnterSelection).toHaveBeenCalledTimes(1);
    expect(onEnterSelection.mock.calls[0][0]).toMatchObject({ text: "one" });
    expect(onEnterDiagnostic).not.toHaveBeenCalled();
    expect(view.content()).toBe("one\ntwo");
  });

  it("opens the diagnostic menu instead of splitting when Enter is pressed inside a squiggle", () => {
    const onEnterSelection = vi.fn();
    const onEnterDiagnostic = vi.fn();
    const view = new WysiwygView({ onEnterSelection, onEnterDiagnostic });
    document.body.append(view.element);
    view.setContent("teh cat sat.");
    const pm = view.element.querySelector(".ProseMirror") as HTMLElement;
    pm.focus();
    select(view, 1, 1);
    const paragraph = view.currentProofreadingParagraph()!;
    const [mapped] = view.setProofreadingDiagnostics(paragraph, [
      {
        rule_id: "R",
        category: "TYPOS",
        severity: "warning",
        message: "m",
        start: 0,
        end: 3,
        replacements: [],
        in_focus: true,
      },
    ]);
    expect(mapped).toMatchObject({ from: 1, to: 4 });

    pm.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));

    expect(onEnterDiagnostic).toHaveBeenCalledTimes(1);
    expect(onEnterDiagnostic.mock.calls[0][0]).toMatchObject({ from: 1, to: 4 });
    expect(onEnterSelection).not.toHaveBeenCalled();
    expect(view.content()).toBe("teh cat sat.");
  });

  it("defaults the editable language to en-US", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("hello");

    expect(view.element.querySelector(".ProseMirror")?.getAttribute("lang")).toBe("en-US");
    expect(view.getLanguage()).toBe("en-US");
  });

  it("turns off the browser's native spellchecker on the editable", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("hello");

    expect(view.element.querySelector(".ProseMirror")?.getAttribute("spellcheck")).toBe("false");
  });

  it("setLanguage writes the lang attribute onto the editable", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("hello");
    view.setLanguage("en-GB");

    expect(view.element.querySelector(".ProseMirror")?.getAttribute("lang")).toBe("en-GB");
    expect(view.getLanguage()).toBe("en-GB");
  });

  it("keeps the chosen language across setContent", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("one");
    view.setLanguage("de");
    view.setContent("two");

    expect(view.element.querySelector(".ProseMirror")?.getAttribute("lang")).toBe("de");
  });

  it("destroy detaches the editor", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("x");
    view.destroy();

    expect(view.element.querySelector("p")).toBeNull();
  });
});

describe("WysiwygView canonical round trip", () => {
  it("round-trips a canonical file byte-for-byte including front matter and span ids", () => {
    const file = [
      "---",
      "id: c1",
      "title: Opening 1",
      "---",
      "",
      '<span data-par-id="p-1">',
      "One.",
      "Two.",
      "</span>",
      "",
      '<span data-par-id="p-2">',
      "Three.",
      "</span>",
    ].join("\n");
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(file);

    expect(view.element.textContent).not.toContain("data-par-id");
    expect(view.element.textContent).not.toContain("title:");
    expect(view.content()).toBe(file);
  });

  it("keeps a paragraph's id when its text is edited", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p-1">\nChapter text.\n</span>');

    const tr = view.view.state.tr;
    tr.insertText("X", 4);
    view.view.dispatch(tr);

    expect(view.content()).toBe('<span data-par-id="p-1">\nChaXpter text.\n</span>');
  });

  it("re-emits a hard-break line as backslash and hides it from view", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p-1">\nLine one.\\\nLine two.\n</span>');

    expect(view.element.textContent).not.toContain("\\");
    expect(view.element.querySelector("br")).not.toBeNull();
    expect(view.content()).toBe('<span data-par-id="p-1">\nLine one.\\\nLine two.\n</span>');
  });

  it("exposes the visible body separately for dirty comparison", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p-1">\nOne.\nTwo.\n</span>\n\n<span data-par-id="p-2">\nThree.\n</span>');

    expect(view.plainContent()).toBe("One.\nTwo.\n\nThree.");
  });

  it("unescapes HTML entities in the plain body so a clean file stays clean", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p-1">\nMiss Adams&#x27; brother.\n</span>');

    expect(view.plainContent()).toBe("Miss Adams' brother.");
  });

  it("reads legacy data-quote-type and compares the layout signature for a file ending in a newline", () => {
    const buffer = [
      "---",
      "id: c1",
      "title: Opening 1",
      "---",
      "",
      '<span data-par-id="p-1" data-quote-type="reading">',
      "Quoted.",
      "</span>",
      "",
      '<span data-par-id="p-2">',
      "Plain.",
      "</span>",
      "",
    ].join("\n");
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(buffer);

    expect(view.plainContent()).toBe(chapterBody(buffer));
    expect(view.layoutSignature().split("\u241F")).toEqual([
      "quoted\u241Ereading",
      "normal\u241E",
      "normal\u241E",
    ]);
    expect(view.layoutSignature()).toBe(layoutSignatureOf(buffer));

    expect(view.setLayoutByIds(["p-1"], [0], { kind: "quoted", variant: "writing" })).toBe(true);
    expect(view.layoutSignature()).not.toBe(layoutSignatureOf(buffer));
  });

  it("lets a duplicated paragraph id fall back to a new (span-free) paragraph", () => {
    const doc = bufferToDocWithIds("X.\n\nY.", ["dup", "dup"]);
    expect(docToCanonical(doc)).toBe('<span data-par-id="dup">\nX.\n</span>\n\nY.');
  });

  it("carries the span's data-layout-kind and data-layout-variant into the paragraph attrs", () => {
    const doc = bufferToDocWithIds(
      "Quoted.\n\nPlain.",
      ["p1", "p2"],
      [{ kind: "quoted", variant: "reading" }, null],
    );
    const [quoted, plain] = doc.children;
    expect(quoted.attrs.layoutKind).toBe("quoted");
    expect(quoted.attrs.layoutVariant).toBe("reading");
    expect(plain.attrs.layoutKind).toBe("normal");
    expect(plain.attrs.layoutVariant).toBe("");
  });

  it("emits the layout attributes on the span of a quoted paragraph", () => {
    const doc = bufferToDocWithIds(
      "Quoted.\n\nPlain.",
      ["p1", "p2"],
      [{ kind: "quoted", variant: "writing" }, null],
    );
    expect(docToCanonical(doc)).toBe(
      '<span data-par-id="p1" data-layout-kind="quoted" data-layout-variant="writing">\nQuoted.\n</span>\n\n<span data-par-id="p2">\nPlain.\n</span>',
    );
  });

  it("omits the attribute on an unquoted paragraph", () => {
    const doc = bufferToDocWithIds("Plain.", ["p1"], [null]);
    expect(docToCanonical(doc)).toBe('<span data-par-id="p1">\nPlain.\n</span>');
  });
});

describe("WysiwygView quoted paragraphs", () => {
  it("renders quoted paragraphs indented and unquoted ones untouched", () => {
    const view = new WysiwygView();
    view.setContent(
      '<span data-par-id="p-1" data-layout-kind="quoted" data-layout-variant="reading">\nQuoted.\n</span>\n\n<span data-par-id="p-2">\nPlain.\n</span>',
    );

    const quoted = view.element.querySelector(
      "p.quoted[data-layout-kind='quoted'][data-layout-variant='reading']",
    );
    expect(quoted).not.toBeNull();
    expect(quoted!.textContent).toBe("Quoted.");
    const paragraphs = view.element.querySelectorAll("p");
    expect(paragraphs.length).toBe(2);
    expect(paragraphs[1].classList.contains("quoted")).toBe(false);
  });

  it("round-trips the quote type through content()", () => {
    const view = new WysiwygView();
    view.setContent('<span data-par-id="p-1" data-layout-kind="quoted" data-layout-variant="writing">\nQuoted.\n</span>');

    expect(view.content()).toBe(
      '<span data-par-id="p-1" data-layout-kind="quoted" data-layout-variant="writing">\nQuoted.\n</span>',
    );
  });

  it("keeps the quote type when the paragraph's text is edited", () => {
    const view = new WysiwygView();
    view.setContent('<span data-par-id="p-1" data-layout-kind="quoted" data-layout-variant="reading">\nQuoted.\n</span>');

    const paragraph = view.element.querySelector("p.quoted")!;
    // type into the paragraph: replace its text content
    const viewAny = view as unknown as { view: { dispatch: (tr: unknown) => void; state: { tr: { insertText: (t: string, from: number, to: number) => unknown } } } };
    viewAny.view.dispatch(viewAny.view.state.tr.insertText(" Also.", 8, 8));

    expect(view.content()).toContain('data-layout-variant="reading"');
    void paragraph;
  });

  it("reports the start and end sentence and offset of a selection", () => {
    const view = new WysiwygView();
    view.setContent('<span data-par-id="p-1">\nOne two.\nThree four.\n</span>');
    // content starts at document position 1; select from inside "two" to inside
    // the second sentence, crossing the sentence break.
    select(view, 1 + 4, 1 + 12);

    const context = view.selectionContext();

    expect(context).not.toBeNull();
    expect(context!.paragraphIds).toEqual(["p-1"]);
    expect(context!.paragraphIndexes).toEqual([0]);
    expect(context!.start).toEqual({
      paragraphId: "p-1",
      paragraphIndex: 0,
      sentenceIndex: 0,
      offset: 4,
    });
    expect(context!.end).toEqual({
      paragraphId: "p-1",
      paragraphIndex: 0,
      sentenceIndex: 1,
      offset: 12,
    });
    expect(context!.text).toBe("two. Thr");
  });

  it("names every paragraph a selection spans with its id and index", () => {
    const view = new WysiwygView();
    view.setContent(
      '<span data-par-id="p-1">\nOne.\n</span>\n\n<span data-par-id="p-2">\nTwo.\n</span>\n\n<span data-par-id="p-3">\nThree.\n</span>',
    );
    // Each paragraph node is 6 wide; select from "One." to inside "Three.".
    select(view, 3, 16);

    const context = view.selectionContext();

    expect(context).not.toBeNull();
    expect(context!.paragraphIds).toEqual(["p-1", "p-2", "p-3"]);
    expect(context!.paragraphIndexes).toEqual([0, 1, 2]);
    expect(context!.start).toMatchObject({ paragraphId: "p-1", paragraphIndex: 0, offset: 2 });
    expect(context!.end).toMatchObject({ paragraphId: "p-3", paragraphIndex: 2, offset: 3 });
    expect(context!.text).toBe("e. Two. Thr");
  });

  it("returns null when nothing is selected", () => {
    const view = new WysiwygView();
    view.setContent("Plain text.");

    expect(view.selectionContext()).toBeNull();
  });

  it("reports a uniform layout and treats a mixed selection as normal", () => {
    const view = new WysiwygView();
    view.setContent(
      '<span data-par-id="p-1" data-layout-kind="quoted" data-layout-variant="reading">\nOne.\n</span>\n\n<span data-par-id="p-2" data-layout-kind="quoted" data-layout-variant="reading">\nTwo.\n</span>\n\n<span data-par-id="p-3">\nThree.\n</span>',
    );
    select(view, 3, 9);
    expect(view.selectionContext()!.layout).toEqual({ kind: "quoted", variant: "reading" });

    select(view, 3, 16);
    expect(view.selectionContext()!.layout).toEqual({ kind: "normal", variant: "" });
  });

  it("quotes the named paragraphs, matching ids before indexes", () => {
    const view = new WysiwygView();
    view.setContent(
      '<span data-par-id="p-1">\nOne.\n</span>\n\n<span data-par-id="p-2">\nTwo.\n</span>',
    );

    expect(view.setLayoutByIds(["p-2"], [0], { kind: "quoted", variant: "writing" })).toBe(true);

    const blocks = view.content().split("\n\n");
    expect(blocks[0]).toBe('<span data-par-id="p-1">\nOne.\n</span>');
    expect(blocks[1]).toBe(
      '<span data-par-id="p-2" data-layout-kind="quoted" data-layout-variant="writing">\nTwo.\n</span>',
    );
  });

  it("falls back to the paragraph index when an unsaved paragraph has no id", () => {
    const view = new WysiwygView();
    view.setContent("One.\n\nTwo.");
    select(view, 1, 9);

    expect(view.selectionContext()!.paragraphIds).toEqual([null, null]);
    expect(view.setLayoutByIds([null, null], [1], { kind: "quoted", variant: "reading" })).toBe(true);

    const blocks = view.content().split("\n\n");
    expect(blocks[0]).toBe("One.");
    expect(blocks[1]).toMatch(
      /<span data-par-id="[^"]+" data-layout-kind="quoted" data-layout-variant="reading">\nTwo.\n<\/span>/,
    );
  });

  it("assigns an id to a paragraph that had none when quoting it", () => {
    const view = new WysiwygView();
    view.setContent("Plain.");

    expect(view.setLayoutByIds([null], [0], { kind: "quoted", variant: "reading" })).toBe(true);

    expect(view.content()).toMatch(
      /<span data-par-id="[^"]+" data-layout-kind="quoted" data-layout-variant="reading">\nPlain.\n<\/span>/,
    );
  });

  it("clears the layout when asked for the normal one", () => {
    const view = new WysiwygView();
    view.setContent('<span data-par-id="p-1" data-layout-kind="quoted" data-layout-variant="reading">\nPlain.\n</span>');

    expect(view.setLayoutByIds(["p-1"], [0], { kind: "normal", variant: "" })).toBe(true);

    expect(view.content()).toBe('<span data-par-id="p-1">\nPlain.\n</span>');
  });

  it("notifies onSelectionChange when the selection moves or collapses", () => {
    const onSelectionChange = vi.fn();
    const view = new WysiwygView({ onSelectionChange });
    view.setContent('<span data-par-id="p-1">\nOne.\n</span>\n\n<span data-par-id="p-2">\nTwo.\n</span>');

    select(view, 1, 5);
    expect(onSelectionChange).toHaveBeenCalledTimes(1);

    select(view, 7, 11);
    expect(onSelectionChange).toHaveBeenCalledTimes(2);

    select(view, 7, 7);
    expect(onSelectionChange).toHaveBeenCalledTimes(3);
  });
});

describe("WysiwygView proofreading", () => {
  function diagnostic(overrides: Record<string, unknown> = {}) {
    return {
      rule_id: "MORFOLOGIK_RULE_EN_US",
      category: "TYPOS",
      severity: "warning",
      message: "Possible spelling mistake",
      start: 0,
      end: 3,
      replacements: ["the"],
      in_focus: true,
      ...overrides,
    };
  }

  function paragraphWithCursor(content = "teh cat sat.") {
    const view = new WysiwygView();
    view.setContent(content);
    select(view, 1, 1);
    const paragraph = view.currentProofreadingParagraph();
    expect(paragraph).not.toBeNull();
    return { view, paragraph: paragraph! };
  }

  it("describes the cursor paragraph, its text and its focused sentence", () => {
    const view = new WysiwygView();
    view.setContent('<span data-par-id="p-1">\nOne.\nTwo.\n</span>\n\nNext.');
    select(view, 7, 7);

    const paragraph = view.currentProofreadingParagraph();

    expect(paragraph).toEqual({
      paragraphId: "p-1",
      paragraphIndex: 0,
      text: "One. Two.",
      focus: { start: 5, end: 9 },
      contentStart: 1,
      contentEnd: 10,
    });
  });

  it("returns null when the view is not mounted", () => {
    expect(new WysiwygView().currentProofreadingParagraph()).toBeNull();
  });

  it("maps paragraph-relative diagnostics onto document positions", () => {
    const { view, paragraph } = paragraphWithCursor();

    const mapped = view.setProofreadingDiagnostics(paragraph, [diagnostic()]);

    expect(mapped).toHaveLength(1);
    expect(mapped[0]).toMatchObject({ from: 1, to: 4, word: "teh" });
    const mark = view.element.querySelector(".proofreading-warning");
    expect(mark?.textContent).toBe("teh");
    expect(mark?.getAttribute("data-severity")).toBe("warning");
  });

  it("maps an info diagnostic to the info class", () => {
    const { view, paragraph } = paragraphWithCursor();
    view.setProofreadingDiagnostics(paragraph, [
      diagnostic({ severity: "info", start: 4, end: 7, message: "Style" }),
    ]);

    expect(view.element.querySelector(".proofreading-info")?.textContent).toBe("cat");
  });

  it("clears the decorations and ignores out-of-range diagnostics", () => {
    const { view, paragraph } = paragraphWithCursor();
    view.setProofreadingDiagnostics(paragraph, [diagnostic({ start: 90, end: 99 })]);
    expect(view.element.querySelector(".proofreading-warning")).toBeNull();

    view.setProofreadingDiagnostics(paragraph, [diagnostic()]);
    expect(view.element.querySelector(".proofreading-warning")).not.toBeNull();

    view.clearProofreadingDiagnostics();
    expect(view.element.querySelector(".proofreading-warning")).toBeNull();
  });

  it("finds the diagnostic at a document position", () => {
    const { view, paragraph } = paragraphWithCursor();
    const [mapped] = view.setProofreadingDiagnostics(paragraph, [diagnostic()]);

    expect(view.diagnosticAtPos(2)?.rule_id).toBe(mapped.rule_id);
    expect(view.diagnosticAtPos(8)).toBeNull();
  });

  it("replaces a diagnostic range in one transaction", () => {
    const { view, paragraph } = paragraphWithCursor();
    const [mapped] = view.setProofreadingDiagnostics(paragraph, [diagnostic()]);

    expect(view.applyProofreadingReplacement(mapped, "the")).toBe(true);
    expect(view.plainContent()).toBe("the cat sat.");
  });

  it("refuses a replacement whose range has fallen outside the document", () => {
    const { view, paragraph } = paragraphWithCursor();
    const [mapped] = view.setProofreadingDiagnostics(paragraph, [diagnostic()]);

    expect(view.applyProofreadingReplacement({ ...mapped, from: 90, to: 99 }, "the")).toBe(false);
  });

  it("keeps the decoration on the same text as the user types before it", () => {
    const { view, paragraph } = paragraphWithCursor();
    view.setProofreadingDiagnostics(paragraph, [diagnostic()]);

    view.view.dispatch(view.view.state.tr.insertText("X ", 1));

    expect(view.element.querySelector(".proofreading-warning")?.textContent).toBe("teh");
  });
});
describe("inline formatting", () => {
  it("parses nested style spans into format marks", () => {
    const buffer = '<span data-par-id="p1">\nHello <span style="font-style: italic">wide </span>world.\n</span>';
    const doc = bufferToDocWithIds(buffer, ["p1"]);
    const paragraph = doc.child(0);
    const children: Array<{ text: string; marks: string[] }> = [];
    paragraph.forEach((node) => {
      if (node.isText && node.text) {
        children.push({ text: node.text, marks: node.marks.map((mark) => mark.type.name) });
      }
    });
    expect(children).toContainEqual({ text: "wide ", marks: ["format"] });
  });

  it("combines nested style spans", () => {
    const buffer =
      '<span data-par-id="p1">\n<span style="font-style: italic">it <span style="font-weight: bold">both</span></span> plain.\n</span>';
    const canonical = docToCanonical(bufferToDocWithIds(buffer, ["p1"]));
    expect(canonical).toContain('<span style="font-style: italic">it </span>');
    expect(canonical).toContain('<span style="font-style: italic; font-weight: bold">both</span>');
  });

  it("round-trips formatting spans through canonical markdown", () => {
    const buffer =
      '<span data-par-id="p1">\nHello <span style="font-style: italic; font-weight: bold">wide </span>world.\n</span>';
    expect(docToCanonical(bufferToDocWithIds(buffer, ["p1"]))).toBe(buffer);
  });

  it("strips inline formatting spans from the plain body so a clean file stays clean", () => {
    const buffer =
      '<span data-par-id="p1">\nHello <span style="font-style: italic">wide </span>world.\n</span>';
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(buffer);

    expect(view.plainContent()).toBe("Hello wide world.");
    expect(view.plainContent()).toBe(chapterBody(buffer));
  });

  it("reads an underline written as a font-style, and saves it as a text decoration", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p1">\n<span style="font-style: underline; font-weight: bold">Hello</span> world.\n</span>');

    const shown = Array.from(view.element.querySelectorAll<HTMLElement>("p span")).find(
      (span) => span.textContent === "Hello",
    )!;
    expect(shown.style.textDecoration).toBe("underline");
    expect(shown.style.fontWeight).toBe("bold");
    expect(view.content()).toContain('<span style="font-weight: bold; text-decoration: underline">Hello</span>');
  });

  it("shows and saves text that is italic and underlined at once", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    const both = '<span style="font-style: italic; text-decoration: underline">Hello</span>';
    view.setContent(`<span data-par-id="p1">\n${both} world.\n</span>`);

    const shown = Array.from(view.element.querySelectorAll<HTMLElement>("p span")).find(
      (span) => span.textContent === "Hello",
    )!;
    expect(shown.style.fontStyle).toBe("italic");
    expect(shown.style.textDecoration).toBe("underline");
    expect(view.content()).toContain(both);
  });

  it("gives a nested underline span the italics of the span around it", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(
      '<span data-par-id="p1">\n<span style="font-style: italic">it <span style="text-decoration: underline">both</span></span> plain.\n</span>',
    );

    expect(view.content()).toContain('<span style="font-style: italic; text-decoration: underline">both</span>');
  });

  it("underlines italic text without losing the italics", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p1">\n<span style="font-style: italic">Hello</span> world.\n</span>');
    select(view, 1, 6);

    expect(view.applyFormat({ decoration: "underline" })).toBe(true);
    expect(view.content()).toContain('<span style="font-style: italic; text-decoration: underline">Hello</span>');
    expect(view.selectionContext()!.format.decoration).toBe("underline");
  });

  it("shows a normal font family in the editor's font, and still saves it as normal", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    const normal = '<span style="font-family: normal">Hello</span>';
    view.setContent(`<span data-par-id="p1">\n${normal} world.\n</span>`);

    const shown = Array.from(view.element.querySelectorAll<HTMLElement>("p span")).find(
      (span) => span.textContent === "Hello",
    )!;
    expect(shown.getAttribute("style")).toContain("font-family: var(--font-wysiwyg)");
    expect(view.content()).toContain(normal);
  });

  it("keeps each word's own formatting when a patch covers words formatted differently", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p1">\n<span style="font-weight: bold">Hello</span> world.\n</span>');
    select(view, 1, 12);

    view.applyFormat({ family: "monospace" });

    expect(view.content()).toContain(
      '<span style="font-weight: bold; font-family: monospace">Hello</span><span style="font-family: monospace"> world</span>',
    );
  });

  it("applies a formatting patch to the current selection", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p1">\nHello world.\n</span>');
    select(view, 1, 6);

    expect(view.applyFormat({ weight: "bold" })).toBe(true);
    expect(view.content()).toContain('<span style="font-weight: bold">Hello</span>');
    expect(view.selectionContext()!.format.weight).toBe("bold");
  });
});

function highlightedNames(view: WysiwygView): string[] {
  return Array.from(view.element.querySelectorAll(".mention-highlight")).map((name) => name.textContent ?? "");
}

describe("WysiwygView mention highlight", () => {
  const buffer = [
    '<span data-par-id="p-1" data-mentions="Jael Stone,Karakas">',
    '<span character="Jael Stone">Jael</span> met <span character="Karakas">Karakas</span>. <span character="Jael Stone">Jay</span> smiled.',
    "</span>",
    "",
    '<span data-par-id="p-2" data-mentions="Jael Stone">',
    "She left.",
    "</span>",
    "",
    '<span data-par-id="p-3" data-mentions="Jael Stone,Otto Stone">',
    '<span character="Jael Stone">Miss Stone</span> missed <span character="Otto Stone">Stone</span>.',
    "</span>",
  ].join("\n");

  function mounted(): WysiwygView {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(buffer);
    return view;
  }

  it("highlights each place the character is named, by any name, and nothing around it", () => {
    const view = mounted();

    view.highlightMentionsOf("Jael Stone");

    expect(highlightedNames(view)).toEqual(["Jael", "Jay", "Miss Stone"]);
    expect(view.element.querySelector("p.mention-highlight")).toBeNull();
  });

  it("matches a whole title, not part of one", () => {
    const view = mounted();

    view.highlightMentionsOf("Stone");

    expect(highlightedNames(view)).toEqual([]);
  });

  it("clears the highlight when given no character", () => {
    const view = mounted();
    view.highlightMentionsOf("Karakas");

    view.highlightMentionsOf(null);

    expect(highlightedNames(view)).toEqual([]);
  });

  it("keeps the highlight on the name while the writer edits", () => {
    const view = mounted();
    view.highlightMentionsOf("Karakas");

    view.view.dispatch(view.view.state.tr.insertText("Then ", 1));

    expect(highlightedNames(view)).toEqual(["Karakas"]);
  });
});

describe("WysiwygView filtered mentions", () => {
  const buffer = [
    '<span data-par-id="p-1" data-mentions="Jael,Karakas">',
    'Jael met <span character="Karakas">Karakas</span>.',
    "</span>",
    "",
    '<span data-par-id="p-2" data-mentions="Karakas">',
    '<span character="Karakas">Karakas</span> left.',
    "</span>",
  ].join("\n");

  function classesOf(view: WysiwygView): string[][] {
    return Array.from(view.element.querySelectorAll("p")).map((p) =>
      p.classList.contains("filtered-mention") ? ["filtered-mention"] : [],
    );
  }

  it("marks the paragraphs that mention the filtered character, and keeps them across loads", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.highlightFilteredMentionsOf("Jael");

    view.setContent(buffer);

    expect(classesOf(view)).toEqual([["filtered-mention"], []]);
  });

  it("keeps the filter's mark apart from the hover highlight", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(buffer);
    view.highlightFilteredMentionsOf("Jael");

    view.highlightMentionsOf("Karakas");
    expect(classesOf(view)).toEqual([["filtered-mention"], []]);
    expect(highlightedNames(view)).toEqual(["Karakas", "Karakas"]);

    view.highlightMentionsOf(null);
    expect(classesOf(view)).toEqual([["filtered-mention"], []]);
    expect(highlightedNames(view)).toEqual([]);

    view.highlightFilteredMentionsOf(null);
    expect(classesOf(view)).toEqual([[], []]);
  });
});

describe("WysiwygView filtered speech", () => {
  const buffer = [
    '<span data-par-id="p-1">',
    '“<span speaker="Jael" utterance="u-1">Go now,</span>” Jael said. “<span speaker="Tobi" utterance="u-2">Why?</span>”',
    "</span>",
    "",
    '<span data-par-id="p-2">',
    '“<span speaker="Jael" utterance="u-3">Because.</span>”',
    "</span>",
  ].join("\n");

  function marked(view: WysiwygView): string[] {
    return Array.from(view.element.querySelectorAll(".filtered-speech")).map((node) => node.textContent ?? "");
  }

  it("marks only the words the filtered character speaks, not their paragraphs, and keeps them across loads", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.highlightFilteredSpeechOf("Jael");

    view.setContent(buffer);

    expect(marked(view)).toEqual(["Go now,", "Because."]);
    expect(view.element.querySelectorAll("p.filtered-speech, p.filtered-mention")).toHaveLength(0);
  });

  it("follows a change of character and clears with null", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(buffer);

    view.highlightFilteredSpeechOf("Tobi");
    expect(marked(view)).toEqual(["Why?"]);

    view.highlightFilteredSpeechOf(null);
    expect(marked(view)).toEqual([]);
  });

  it("keeps marking the quote as the writer types elsewhere", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(buffer);
    view.highlightFilteredSpeechOf("Jael");

    view.view.dispatch(view.view.state.tr.insertText("Then ", 1));

    expect(marked(view)).toEqual(["Go now,", "Because."]);
  });
});

describe("character name spans", () => {
  it("keeps the enclosing formatting after a name span closes", () => {
    const buffer =
      '<span data-par-id="p1">\n<span style="font-weight: bold">Hi <span character="Jael">Jael</span> there</span>.\n</span>';

    const canonical = docToCanonical(bufferToDocWithIds(buffer, ["p1"]));

    expect(canonical).toContain('<span style="font-weight: bold">Hi Jael there</span>.');
  });

  it("joins the formatting the writer splits around a name", () => {
    const buffer =
      '<span data-par-id="p1">\n<span style="font-weight: bold">Hello </span>' +
      '<span character="Jael"><span style="font-weight: bold">Jael</span></span>' +
      '<span style="font-weight: bold"> there</span>.\n</span>';

    const canonical = docToCanonical(bufferToDocWithIds(buffer, ["p1"]));

    expect(canonical).toContain('<span style="font-weight: bold">Hello Jael there</span>.');
  });

  it("drops the name span when the editor saves", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent('<span data-par-id="p1">\n<span character="Jael">Jael</span> waited.\n</span>');

    expect(view.content()).not.toContain("character=");
    expect(view.content()).toContain("Jael waited.");
  });
});

describe("hovering a character name", () => {
  const buffer = [
    '<span data-par-id="p-1" data-mentions="Jael">',
    '<span character="Jael">Jael</span> waited.',
    "</span>",
    "",
    '<span data-par-id="p-2" data-mentions="Jael,Ian">',
    '<span character="Jael">Jay</span> saw <span character="Ian">Ian</span>.',
    "</span>",
    "",
    '<span data-par-id="p-3" data-mentions="Ian">',
    "Ian left.",
    "</span>",
  ].join("\n");

  function mounted(): WysiwygView {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(buffer);
    return view;
  }

  function hover(target: Element): void {
    target.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
  }

  it("highlights the character's names throughout the chapter", () => {
    const view = mounted();

    hover(view.element.querySelector('[data-character="Jael"]')!);

    expect(highlightedNames(view)).toEqual(["Jael", "Jay"]);
  });

  it.each([0, 1])("highlights names and pronouns alike, whichever of them is under the pointer", (hovered) => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(
      '<span data-par-id="p-1">\n<span character="Jael">Jael</span> saw him.\n<span character="Jael">She</span> waited.\n</span>',
    );

    hover(view.element.querySelectorAll('[data-character="Jael"]')[hovered]);

    expect(highlightedNames(view)).toEqual(["Jael", "She"]);
  });

  it("clears the highlight when the pointer moves off the name", () => {
    const view = mounted();
    hover(view.element.querySelector('[data-character="Jael"]')!);

    hover(view.element.querySelectorAll("p")[2]);

    expect(highlightedNames(view)).toEqual([]);
  });

  it("clears the highlight when the pointer leaves the editor", () => {
    const view = mounted();
    hover(view.element.querySelector('[data-character="Jael"]')!);

    view.element.dispatchEvent(new MouseEvent("mouseleave"));

    expect(highlightedNames(view)).toEqual([]);
  });

  it("does not stretch the name over text typed straight after it", () => {
    const view = mounted();
    const nameEnd = 1 + "Jael".length;

    view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, nameEnd)));
    view.view.dispatch(view.view.state.tr.insertText("ine"));

    expect(view.element.querySelector('[data-character="Jael"]')?.textContent).toBe("Jael");
  });

  it("keeps the name out of the saved text", () => {
    const view = mounted();

    expect(view.content()).not.toContain("character");
  });
});

describe("WysiwygView format toggles", () => {
  function mounted(body: string): WysiwygView {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent(`<span data-par-id="p1">\n${body}\n</span>`);
    return view;
  }
  function press(view: WysiwygView, key: string): void {
    view.view.dom.dispatchEvent(new KeyboardEvent("keydown", { key, ctrlKey: true, bubbles: true, cancelable: true }));
  }

  it("puts italics on, then takes them off again", () => {
    const view = mounted("Hello world.");
    select(view, 1, 6);

    expect(view.toggleFormat("italic")).toBe(true);
    expect(view.content()).toContain('<span style="font-style: italic">Hello</span>');
    view.toggleFormat("italic");
    expect(view.content()).toContain("\nHello world.\n");
  });

  it("italicises the whole selection when only part of it is italic", () => {
    const view = mounted('<span style="font-style: italic">Hello</span> world.');
    select(view, 1, 12);

    view.toggleFormat("italic");

    expect(view.content()).toContain('<span style="font-style: italic">Hello world</span>');
  });

  it("takes bold off one word without touching the italics on it", () => {
    const view = mounted('<span style="font-style: italic; font-weight: bold">Hello</span> world.');
    select(view, 1, 6);

    view.toggleFormat("bold");

    expect(view.content()).toContain('<span style="font-style: italic">Hello</span>');
  });

  it("underlines and un-underlines italic text, leaving it italic", () => {
    const view = mounted('<span style="font-style: italic">Hello</span> world.');
    select(view, 1, 6);

    view.toggleFormat("underline");
    expect(view.content()).toContain('<span style="font-style: italic; text-decoration: underline">Hello</span>');
    view.toggleFormat("underline");
    expect(view.content()).toContain('<span style="font-style: italic">Hello</span>');
  });

  it("toggles italic, bold and underline with Ctrl-I, Ctrl-B and Ctrl-U", () => {
    const view = mounted("Hello world.");
    select(view, 1, 6);

    press(view, "i");
    press(view, "b");
    press(view, "u");
    expect(view.content()).toContain(
      '<span style="font-style: italic; font-weight: bold; text-decoration: underline">Hello</span>',
    );
    press(view, "i");
    expect(view.content()).toContain('<span style="font-weight: bold; text-decoration: underline">Hello</span>');
  });

  it("does nothing for Ctrl-B with nothing selected", () => {
    const view = mounted("Hello world.");
    select(view, 3, 3);
    const before = view.content();

    press(view, "b");

    expect(view.toggleFormat("bold")).toBe(false);
    expect(view.content()).toBe(before);
  });
});
