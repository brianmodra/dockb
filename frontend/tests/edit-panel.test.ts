import { afterEach, describe, expect, it, vi } from "vitest";
import { TextSelection } from "prosemirror-state";
import type { DocumentContentResponse } from "../src/renderer/api/types";
import { EditPanel, type EditPanelApi } from "../src/renderer/layout/editPanel";
import type { WysiwygDiagnostic, WysiwygView } from "../src/renderer/layout/wysiwyg";

function doc(content: string, warnings: string[] = [], summary: DocumentContentResponse["summary"] = null): DocumentContentResponse {
  return { content, summary, warnings };
}

function fakeApi(overrides: Partial<EditPanelApi> = {}): EditPanelApi {
  return {
    getChapterDocument: vi.fn(async (): Promise<DocumentContentResponse> => doc("")),
    saveChapterDocument: vi.fn(
      async (_id: string, content: string): Promise<DocumentContentResponse> => doc(content),
    ),
    ...overrides,
  };
}

function selectInPanel(panel: EditPanel, from: number, to: number): void {
  const wysiwyg = (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
  const doc = wysiwyg.view.state.doc;
  wysiwyg.view.dispatch(wysiwyg.view.state.tr.setSelection(TextSelection.create(doc, from, to)));
}

function typeInPanel(panel: EditPanel, text: string): void {
  const wysiwyg = (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
  const view = wysiwyg.view;
  view.dispatch(view.state.tr.insertText(text, view.state.doc.content.size));
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("EditPanel", () => {
  it("loads the chapter's canonical text into the editor", async () => {
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc("# Title\n\nBody")) });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    expect(api.getChapterDocument).toHaveBeenCalledWith("c1");
    expect(panel.content()).toBe("# Title\n\nBody");
    expect(panel.lastCanonical()).toBe("# Title\n\nBody");
    expect(panel.isDirty()).toBe(false);
  });

  it("shows a character chapter's front matter as an un-editable header line", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc(
          '---\ntitle: Karakas\ncategory: Character\nfirst_name: Kiral\nsurname: Karakas\nage: 34\n---\n\n<span data-par-id="p1">\nBody.\n</span>',
        ),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    const header = panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!;
    expect(header).not.toBeNull();
    expect(header.textContent).toBe("Kiral Karakas - 34");
    expect(header.tagName).not.toBe("INPUT");
    expect(header.getAttribute("contenteditable")).toBe("false");
  });

  it("names a manuscript chapter and its point of view in the header", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\nid: c1\ntitle: Opening 1\npov: Karakas\n---\n\n<span data-par-id="p1">\nBody.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    expect(panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!.textContent).toBe(
      "Opening 1, from the point of view of KarakasThis chapter contains 1 words.",
    );
  });

  it("colours the manuscript title and its point of view separately", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\nid: c1\ntitle: Opening 1\npov: Karakas\n---\n\n<span data-par-id="p1">\nBody.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    const header = panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!;
    expect(header.querySelector<HTMLElement>(".chapter-header__title")!.textContent).toBe("Opening 1");
    expect(header.querySelector<HTMLElement>(".chapter-header__pov")!.textContent).toBe(
      "from the point of view of Karakas",
    );
  });

  it("shows the chapter's word count in black text at the right of the header", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\nid: c1\ntitle: Opening 1\npov: Karakas\n---\n\n<span data-par-id="p1">\nOne two three.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    const wordCount = panel.element.querySelector<HTMLElement>(".chapter-header__word-count")!;
    expect(wordCount).not.toBeNull();
    expect(wordCount.textContent).toBe("This chapter contains 3 words.");
  });

  it("updates the word count as the chapter is edited", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\nid: c1\ntitle: Opening 1\npov: Karakas\n---\n\n<span data-par-id="p1">\nOne.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(panel.element.querySelector<HTMLElement>(".chapter-header__word-count")!.textContent).toBe(
      "This chapter contains 1 words.",
    );

    typeInPanel(panel, " two three");

    expect(panel.element.querySelector<HTMLElement>(".chapter-header__word-count")!.textContent).toBe(
      "This chapter contains 3 words.",
    );
  });

  it("shows no word count on a character chapter header", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\ntitle: Karakas\ncategory: Character\nfirst_name: Kiral\n---\n\n<span data-par-id="p1">\nBody.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    const header = panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!;
    expect(header.textContent).toBe("Kiral");
    expect(header.querySelector(".chapter-header__word-count")).toBeNull();
  });

  it("scrolls the chapter header away with the text inside the edit scroll", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\nid: c1\ntitle: Opening 1\npov: Karakas\n---\n\n<span data-par-id="p1">\nBody.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    const scroll = panel.element.querySelector<HTMLElement>(".edit-scroll")!;
    const header = panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!;
    expect(scroll.contains(header)).toBe(true);
    expect(panel.element.firstElementChild).toBe(scroll);
    const sheet = scroll.firstElementChild!;
    expect(sheet.className).toBe("edit-sheet");
    expect(sheet.contains(header)).toBe(true);
    expect(sheet.contains(panel.element.querySelector(".ProseMirror"))).toBe(true);
  });

  it("hides the header in raw mode, where the front matter is already visible", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\ntitle: Karakas\ncategory: Character\nfirst_name: Kiral\n---\n\n<span data-par-id="p1">\nBody.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setMode("raw");

    const header = panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!;
    expect(header.hidden).toBe(true);
  });

  it("refreshes the pov line in place when a character is assigned to the open chapter", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\nid: c1\ntitle: Opening 1\n---\n\n<span data-par-id="p1">\nBody.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.refreshPovLine("Karakas");

    expect(panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!.textContent).toBe(
      "Opening 1, from the point of view of KarakasThis chapter contains 1 words.",
    );
    expect(panel.lastCanonical()).toContain("pov: Karakas");
    expect(panel.isDirty()).toBe(false);
  });

  it("keeps unsaved edits when the pov line is refreshed", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('---\nid: c1\ntitle: Opening 1\n---\n\n<span data-par-id="p1">\nBody.\n</span>'),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setContent(panel.content().replace("Body.", "CHANGED TEXT"));
    expect(panel.isDirty()).toBe(true);

    panel.refreshPovLine("Karakas");

    expect(panel.content()).toContain("CHANGED TEXT");
    expect(panel.content()).toContain("pov: Karakas");
    expect(panel.isDirty()).toBe(true);
  });

  it("reports the response's warnings through onWarning after a load", async () => {
    const onWarning = vi.fn();
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("# Body", ["The chapter's POV character no longer exists; the pov was cleared"])),
    });
    const panel = new EditPanel({ api });
    panel.onWarning = onWarning;
    document.body.append(panel.element);

    await panel.load("c1");

    expect(onWarning).toHaveBeenCalledWith("The chapter's POV character no longer exists; the pov was cleared");
  });

  it("reports the response's warnings through onWarning after a save", async () => {
    const onWarning = vi.fn();
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("# Body")),
      saveChapterDocument: vi.fn(async () => doc("# Body", ["The pov 'X' did not match any character chapter"])),
    });
    const panel = new EditPanel({ api });
    panel.onWarning = onWarning;
    document.body.append(panel.element);
    await panel.load("c1");
    panel.setContent("# Body");

    await panel.save();

    expect(onWarning).toHaveBeenCalledWith("The pov 'X' did not match any character chapter");
  });

  it("greys out and blocks input while a load is in flight", async () => {
    let release!: (value: DocumentContentResponse) => void;
    const api = fakeApi({
      getChapterDocument: vi
        .fn(() => new Promise<DocumentContentResponse>((resolve) => (release = resolve)))
        .mockImplementationOnce(async (): Promise<DocumentContentResponse> => doc("First")),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    const pending = panel.load("c2");

    expect(panel.element.classList.contains("is-busy")).toBe(true);
    expect(panel.element.querySelector(".cm-content")!.getAttribute("contenteditable")).toBe("false");
    expect(panel.element.querySelector(".ProseMirror")!.getAttribute("contenteditable")).toBe("false");

    release(doc("# Later\n"));
    await pending;

    expect(panel.element.classList.contains("is-busy")).toBe(false);
    expect(panel.element.querySelector(".cm-content")!.getAttribute("contenteditable")).not.toBe("false");
    expect(panel.element.querySelector(".ProseMirror")!.getAttribute("contenteditable")).not.toBe("false");
  });

  it("greys out and blocks input while a save is in flight", async () => {
    let release!: (value: DocumentContentResponse) => void;
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("First")),
      saveChapterDocument: vi.fn(
        () => new Promise<DocumentContentResponse>((resolve) => (release = resolve)),
      ),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    panel.setContent("# Edited\n");

    const pending = panel.save();

    expect(panel.element.classList.contains("is-busy")).toBe(true);
    expect(panel.element.querySelector(".ProseMirror")!.getAttribute("contenteditable")).toBe("false");

    release(doc("# Edited\n"));
    await pending;

    expect(panel.element.classList.contains("is-busy")).toBe(false);
    expect(panel.element.querySelector(".ProseMirror")!.getAttribute("contenteditable")).not.toBe("false");
  });

  it("offers the selected text's actions on right-click without a menu", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('<span data-par-id="p-1">\nOne.\n</span>\n\n<span data-par-id="p-2">\nTwo.\n</span>'),
      ),
    });
    const onSelectionActions = vi.fn();
    const panel = new EditPanel({ api, onSelectionActions });
    document.body.append(panel.element);
    await panel.load("c1");

    selectInPanel(panel, 3, 9);
    const paragraph = panel.element.querySelector("p")!;
    const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
    paragraph.dispatchEvent(event);

    expect(event.defaultPrevented).toBe(true);
    expect(onSelectionActions).toHaveBeenCalledTimes(1);
    expect(onSelectionActions.mock.calls[0][0]).toMatchObject({
      paragraphIds: ["p-1", "p-2"],
      paragraphIndexes: [0, 1],
      layout: { kind: "normal", variant: "" },
      text: "e. Tw",
    });
    expect(document.querySelector("[data-testid='context-menu']")).toBeNull();
  });

  it("offers a squiggle's actions on right-click only when no text is selected", async () => {
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc("teh cat")) });
    const onDiagnostic = vi.fn();
    const onSelectionActions = vi.fn();
    const panel = new EditPanel({ api, onDiagnostic, onSelectionActions });
    document.body.append(panel.element);
    await panel.load("c1");
    const diagnostic: WysiwygDiagnostic = {
      rule_id: "MORFOLOGIK_RULE_EN_US",
      category: "TYPOS",
      severity: "warning",
      message: "Possible spelling mistake",
      start: 0,
      end: 3,
      replacements: ["the"],
      in_focus: true,
      from: 1,
      to: 4,
      word: "teh",
    };
    const wysiwyg = (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
    vi.spyOn(wysiwyg, "diagnosticAtPoint").mockReturnValue(diagnostic);
    const rightClick = () => {
      const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: 10, clientY: 20 });
      panel.element.querySelector("p")!.dispatchEvent(event);
      expect(event.defaultPrevented).toBe(true);
    };

    rightClick();
    expect(onDiagnostic).toHaveBeenCalledWith(diagnostic);
    expect(onSelectionActions).not.toHaveBeenCalled();

    onDiagnostic.mockClear();
    selectInPanel(panel, 1, 5);
    rightClick();
    expect(onSelectionActions).toHaveBeenCalledTimes(1);
    expect(onDiagnostic).not.toHaveBeenCalled();
  });

  it("leaves the browser menu alone when no text is selected", async () => {
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc("Body text.")) });
    const onSelectionActions = vi.fn();
    const panel = new EditPanel({ api, onSelectionActions });
    document.body.append(panel.element);
    await panel.load("c1");

    const paragraph = panel.element.querySelector("p")!;
    const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
    paragraph.dispatchEvent(event);

    expect(event.defaultPrevented).toBe(false);
    expect(onSelectionActions).not.toHaveBeenCalled();
    expect(document.querySelector("[data-testid='context-menu']")).toBeNull();
  });

  it("quotes and unquotes the named paragraphs from a response-area action", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc('<span data-par-id="p-1">\nOne.\n</span>')),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(
      panel.applyQuote({
        layout: { kind: "quoted", variant: "reading" },
        paragraph_ids: ["p-1"],
        paragraph_indexes: [0],
      }),
    ).toBe(true);
    expect(panel.content()).toContain('data-layout-variant="reading"');
    expect(panel.isDirty()).toBe(true);

    expect(
      panel.applyQuote({
        layout: { kind: "normal", variant: "" },
        paragraph_ids: ["p-1"],
        paragraph_indexes: [0],
      }),
    ).toBe(true);
    expect(panel.content()).not.toContain("data-layout-kind");
  });

  it("falls back to the paragraph index when a quoted paragraph has no id", async () => {
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc("One.\n\nTwo.")) });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(
      panel.applyQuote({
        layout: { kind: "quoted", variant: "writing" },
        paragraph_ids: [null, null],
        paragraph_indexes: [1],
      }),
    ).toBe(true);

    const blocks = panel.content().split("\n\n");
    expect(blocks[0]).toBe("One.");
    expect(blocks[1]).toMatch(/data-layout-variant="writing"/);
  });

  it("refuses a quote action with an unknown type or a malformed identity", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc('<span data-par-id="p-1">\nOne.\n</span>')),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(
      panel.applyQuote({
        layout: { kind: "quoted", variant: "read" },
        paragraph_ids: ["p-1"],
        paragraph_indexes: [0],
      }),
    ).toBe(false);
    expect(
      panel.applyQuote({
        layout: { kind: "quoted", variant: "reading" },
        paragraph_ids: [7],
        paragraph_indexes: [0],
      }),
    ).toBe(false);
    expect(panel.applyQuote(null)).toBe(false);
    expect(panel.content()).not.toContain("data-layout-kind");
  });

  it("refuses a quote action in the raw view", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc('<span data-par-id="p-1">\nOne.\n</span>')),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    panel.setMode("raw");

    expect(
      panel.applyQuote({
        layout: { kind: "quoted", variant: "reading" },
        paragraph_ids: ["p-1"],
        paragraph_indexes: [0],
      }),
    ).toBe(false);
    expect(panel.content()).not.toContain("data-layout-kind");
  });

  it("notifies onSelectionChange when the selection changes or another chapter loads", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () =>
        doc('<span data-par-id="p-1">\nOne.\n</span>\n\n<span data-par-id="p-2">\nTwo.\n</span>'),
      ),
    });
    const onSelectionChange = vi.fn();
    const panel = new EditPanel({ api, onSelectionChange });
    document.body.append(panel.element);
    await panel.load("c1");
    onSelectionChange.mockClear();

    selectInPanel(panel, 1, 5);
    expect(onSelectionChange).toHaveBeenCalledTimes(1);

    await panel.load("c2");
    expect(onSelectionChange).toHaveBeenCalledTimes(2);
  });

  it("open saves the dirty buffer before loading another chapter", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("Second")),
      saveChapterDocument: vi.fn(async (_id: string, content: string) => doc(content)),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    panel.setContent("# Edited\n");

    await panel.open("c2");

    const saveOrder = vi.mocked(api.saveChapterDocument).mock.invocationCallOrder[0];
    const loadOrders = vi.mocked(api.getChapterDocument).mock.invocationCallOrder;
    expect(saveOrder).toBeLessThan(loadOrders[loadOrders.length - 1]);
    expect(api.saveChapterDocument).toHaveBeenCalledWith("c1", "# Edited\n");
    expect(api.getChapterDocument).toHaveBeenLastCalledWith("c2");
    expect(panel.isDirty()).toBe(false);
  });

  it("open keeps the editor on the chapter when the save fails", async () => {
    const onMessage = vi.fn();
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("First")),
      saveChapterDocument: vi.fn(async () => {
        throw new Error("backend down");
      }),
    });
    const panel = new EditPanel({ api });
    panel.onMessage = onMessage;
    document.body.append(panel.element);
    await panel.load("c1");
    panel.setContent("# Edited\n");

    await panel.open("c2");

    expect(api.getChapterDocument).toHaveBeenCalledTimes(1);
    expect(panel.isDirty()).toBe(true);
    expect(onMessage).toHaveBeenCalledWith(expect.stringContaining("backend down"));
  });

  it("open loads straight away when the buffer is clean", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("Second")),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    await panel.open("c2");

    expect(api.saveChapterDocument).not.toHaveBeenCalled();
    expect(api.getChapterDocument).toHaveBeenLastCalledWith("c2");
  });

  it("open saves and reads nothing when the chapter is already open", async () => {
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("First")),
      saveChapterDocument: vi.fn(async (_id: string, content: string) => doc(content)),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    panel.setContent("# Edited\n");

    await panel.open("c1");

    expect(api.saveChapterDocument).not.toHaveBeenCalled();
    expect(api.getChapterDocument).toHaveBeenCalledTimes(1);
    expect(panel.isDirty()).toBe(true);
    expect(panel.content()).toContain("# Edited");
  });

  it("delegates setLanguage and getLanguage to the WYSIWYG editable", async () => {
    const api = fakeApi();
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(panel.getLanguage()).toBe("en-US");
    panel.setLanguage("fr");
    expect(panel.getLanguage()).toBe("fr");
    expect(panel.element.querySelector(".ProseMirror")?.getAttribute("lang")).toBe("fr");
  });

  it("turns off the browser's native spellchecker in the raw editor", async () => {
    const api = fakeApi();
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(panel.element.querySelector(".cm-content")?.getAttribute("spellcheck")).toBe("false");
  });

  it("clears the loaded chapter so save becomes a no-op", async () => {
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc("# Title\n\nBody")) });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    expect(panel.isDirty()).toBe(false);

    panel.clear();

    expect(panel.content()).toBe("");
    expect(panel.isDirty()).toBe(false);
    expect(await panel.save()).toBeNull();
  });

  it("reports a new chapter load even after edits", async () => {
    const getChapterDocument = vi
      .fn(async () => doc("second"))
      .mockResolvedValueOnce(doc("first"));
    const api = fakeApi({ getChapterDocument });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");
    await panel.load("c1");

    expect(panel.content()).toBe("second");
    expect(panel.isDirty()).toBe(false);
  });

  it("becomes dirty after an edit and clean again once saved", async () => {
    const api = fakeApi();
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    await panel.setContent(" extra");
    expect(panel.isDirty()).toBe(true);

    await panel.save();
    expect(panel.isDirty()).toBe(false);
    expect(api.saveChapterDocument).toHaveBeenCalledWith("c1", expect.stringContaining("extra"));
  });

  it("sends exactly the editor text to the backend on save", async () => {
    const saveChapterDocument = vi.fn(async (_id: string, c: string) => doc(c));
    const api = fakeApi({ saveChapterDocument });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    await panel.setContent("more words");

    await panel.save();
    expect(saveChapterDocument).toHaveBeenCalledWith("c1", "more words");
  });

  it("adopts the returned canonical text as the clean baseline (reformats the buffer)", async () => {
    const api = fakeApi({
      saveChapterDocument: vi.fn(async () => doc("canonicalized body")),
    });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    await panel.setContent("# untidy");

    await panel.save();
    expect(panel.content()).toBe("canonicalized body");
    expect(panel.lastCanonical()).toBe("canonicalized body");
    expect(panel.isDirty()).toBe(false);
  });

  it("reports the saved chapter and the text the server stored", async () => {
    const onSaved = vi.fn();
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("Body")),
      saveChapterDocument: vi.fn(async () => doc("Canonical body")),
    });
    const panel = new EditPanel({ api, onSaved });
    document.body.append(panel.element);
    await panel.load("c1");
    expect(onSaved).not.toHaveBeenCalled();

    await panel.save();

    expect(onSaved.mock.calls).toEqual([["c1", "Canonical body"]]);
  });

  it("reports the editor's text when the save goes to the file cache offline", async () => {
    const onSaved = vi.fn();
    let offline = false;
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc("Body")) });
    const panel = new EditPanel({ api, onSaved, offline: () => offline });
    document.body.append(panel.element);
    await panel.load("c1");
    offline = true;
    typeInPanel(panel, " more");

    await panel.save();

    expect(onSaved.mock.calls).toEqual([["c1", panel.content()]]);
  });

  it("reports nothing saved when the save fails", async () => {
    const onSaved = vi.fn();
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => doc("Body")),
      saveChapterDocument: vi.fn(async () => {
        throw new Error("backend down");
      }),
    });
    const panel = new EditPanel({ api, onSaved });
    document.body.append(panel.element);
    await panel.load("c1");

    await panel.save();

    expect(onSaved).not.toHaveBeenCalled();
  });

  it("writes a save-result message to the console on success", async () => {
    const onMessage = vi.fn();
    const summary = { created: false, changed: 2, added: 1, deleted: 0 };
    const api = fakeApi({ saveChapterDocument: vi.fn(async () => doc("c", [], summary)) });
    const panel = new EditPanel({ api, onMessage });
    document.body.append(panel.element);
    await panel.load("c1");
    await panel.setContent("x y z");

    await panel.save();
    expect(onMessage).toHaveBeenCalledWith(
      expect.stringMatching(/saved/i),
    );
    expect(onMessage).toHaveBeenCalledWith(expect.stringContaining("2"));
  });

  it("writes an error message to the console and stays dirty when saving fails", async () => {
    const onMessage = vi.fn();
    const api = fakeApi({
      saveChapterDocument: vi.fn(async () => {
        throw new Error("boom");
      }),
    });
    const panel = new EditPanel({ api, onMessage });
    document.body.append(panel.element);
    await panel.load("c1");
    await panel.setContent("some text here");

    const result = await panel.save();
    expect(result).toBeNull();
    expect(onMessage).toHaveBeenCalledWith(expect.stringContaining("boom"));
    expect(panel.isDirty()).toBe(true);
  });

  it("routes load failures into the message panel", async () => {
    const onMessage = vi.fn();
    const api = fakeApi({
      getChapterDocument: vi.fn(async () => {
        throw new Error("chapter missing");
      }),
    });
    const panel = new EditPanel({ api, onMessage });
    document.body.append(panel.element);

    await panel.load("c1");
    expect(onMessage).toHaveBeenCalledWith(expect.stringContaining("chapter missing"));
    expect(panel.isDirty()).toBe(false);
  });

  it("still allows a save when the buffer is unchanged", async () => {
    const saveChapterDocument = vi.fn(async (_id: string, c: string) => doc(c));
    const api = fakeApi({ saveChapterDocument });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    await panel.save();
    expect(saveChapterDocument).toHaveBeenCalledTimes(1);
  });

  it("shows only the visible body in wysiwyg and stays clean after loading a canonical file", async () => {
    const canonicalFile = [
      "---",
      "id: c1",
      "title: Opening 1",
      "---",
      "",
      '<span data-par-id="p-1">',
      "Chapter text.",
      "</span>",
    ].join("\n");
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc(canonicalFile)) });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");

    expect(panel.content()).toBe(canonicalFile);
    expect(panel.isDirty()).toBe(false);
  });

  it("does not save an untouched chapter whose canonical file ends with a newline", async () => {
    const canonicalFile = [
      "---",
      "id: c1",
      "title: Opening 1",
      "---",
      "",
      '<span data-par-id="p-1" data-quote-type="reading">',
      "Chapter text.",
      "</span>",
      "",
    ].join("\n");
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc(canonicalFile)) });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(panel.isDirty()).toBe(false);

    await panel.open("c2");

    expect(api.saveChapterDocument).not.toHaveBeenCalled();
  });

  it("stays clean after loading a chapter with inline formatting spans", async () => {
    const canonicalFile = [
      "---",
      "id: c1",
      "title: Fun & Games 21",
      "pov: Karakas",
      "---",
      "",
      '<span data-par-id="p-1">',
      'The botanical gardens were below. <span style="font-style: italic">A stone away.</span>',
      "</span>",
    ].join("\n");
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc(canonicalFile)) });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(panel.isDirty()).toBe(false);
  });

  it("sends the canonical text with span ids to the backend when saving an unchanged canonical file", async () => {
    const canonicalFile = [
      "---",
      "id: c1",
      "title: Opening 1",
      "---",
      "",
      '<span data-par-id="p-1">',
      "Chapter text.",
      "</span>",
    ].join("\n");
    const saveChapterDocument = vi.fn(async (_id: string, c: string) => doc(c));
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc(canonicalFile)), saveChapterDocument });
    const panel = new EditPanel({ api });
    document.body.append(panel.element);

    await panel.load("c1");
    await panel.save();

    expect(saveChapterDocument).toHaveBeenCalledWith("c1", canonicalFile);
  });
});

describe("EditPanel dirty change reporting", () => {
  it("reports clean on load, dirty on edit, and clean again on save", async () => {
    const onDirtyChange = vi.fn();
    const panel = new EditPanel({ api: fakeApi(), onDirtyChange });
    document.body.append(panel.element);

    await panel.load("c1");
    await panel.setContent(" extra");
    await panel.save();

    expect(onDirtyChange.mock.calls.map((call) => call[0])).toEqual([false, true, false]);
  });

  it("reports clean when a dirty buffer is cleared", async () => {
    const onDirtyChange = vi.fn();
    const panel = new EditPanel({ api: fakeApi(), onDirtyChange });
    document.body.append(panel.element);

    await panel.load("c1");
    await panel.setContent(" extra");
    expect(panel.isDirty()).toBe(true);

    panel.clear();

    expect(panel.isDirty()).toBe(false);
    expect(onDirtyChange.mock.calls.map((call) => call[0])).toEqual([false, true, false]);
  });

  it("does not repeat an unchanged dirty state", async () => {
    const onDirtyChange = vi.fn();
    const panel = new EditPanel({ api: fakeApi(), onDirtyChange });
    document.body.append(panel.element);

    await panel.load("c1");
    await panel.setContent(" same");
    await panel.setContent("same ");

    expect(onDirtyChange).toHaveBeenCalledWith(false);
    expect(onDirtyChange.mock.calls.map((call) => call[0])).toEqual([false, true]);
  });
});

describe("EditPanel quote-pair fixes", () => {
  it("fixes both quotes in one transaction (WYSIWYG)", async () => {
    const panel = new EditPanel({
      api: fakeApi({ getChapterDocument: vi.fn(async () => doc('"hello"')) }),
    });
    document.body.append(panel.element);
    await panel.load("c1");

    const diagnostic: WysiwygDiagnostic = {
      rule_id: "EN_QUOTES",
      category: "",
      severity: "warning",
      message: "In English, the correct closing quote is \u201d",
      start: 6,
      end: 7,
      replacements: ["\u201d"],
      in_focus: true,
      from: 7,
      to: 8,
      word: '"',
      pair: { replacement: "\u201d", from: 1, to: 2, partnerReplacement: "\u201c" },
    };

    expect(panel.applyProofreadingPair(diagnostic)).toBe(true);

    const content = panel.content();
    expect(content).toContain("\u201chello\u201d");
    expect(content).not.toContain('"');
  });

  it("refuses a quote-pair fix with a bad partner range (WYSIWYG)", async () => {
    const panel = new EditPanel({
      api: fakeApi({ getChapterDocument: vi.fn(async () => doc('"hello"')) }),
    });
    document.body.append(panel.element);
    await panel.load("c1");

    const diagnostic: WysiwygDiagnostic = {
      rule_id: "EN_QUOTES",
      category: "",
      severity: "warning",
      message: "In English, the correct closing quote is \u201d",
      start: 6,
      end: 7,
      replacements: ["\u201d"],
      in_focus: true,
      from: 7,
      to: 8,
      word: '"',
      pair: { replacement: "\u201d", from: 3, to: 2, partnerReplacement: "\u201c" },
    };

    expect(panel.applyProofreadingPair(diagnostic)).toBe(false);
    expect(panel.content()).toContain('"');
  });
});

describe("EditPanel unsaved change counting", () => {
  it("counts user edits and resets to zero on save", async () => {
    const onChangeCount = vi.fn();
    const api = fakeApi();
    const panel = new EditPanel({ api, onChangeCount });
    document.body.append(panel.element);
    await panel.load("c1");

    expect(panel.unsavedChangeCount()).toBe(0);

    typeInPanel(panel, "a");
    typeInPanel(panel, "b");
    typeInPanel(panel, "c");

    expect(panel.unsavedChangeCount()).toBe(3);
    expect(onChangeCount).toHaveBeenLastCalledWith(3);

    await panel.save();

    expect(panel.unsavedChangeCount()).toBe(0);
    expect(onChangeCount).toHaveBeenLastCalledWith(0);
  });

  it("does not count programmatic replacements as edits", async () => {
    const onChangeCount = vi.fn();
    const panel = new EditPanel({ api: fakeApi(), onChangeCount });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setContent("programmatic");

    expect(panel.unsavedChangeCount()).toBe(0);
    expect(onChangeCount).not.toHaveBeenCalled();
  });
});
describe("EditPanel formatting popup", () => {
  const BODY = '<span data-par-id="p-1">\nOne two three.\n</span>';
  const edge = { left: 100, top: 300, bottom: 318 };
  const rows = [[{ label: "Bold (^B)", function: "format", args: { toggle: "bold" } }]];

  async function opened(onSelectionActions = vi.fn()): Promise<{ panel: EditPanel; wysiwyg: WysiwygView }> {
    const api = fakeApi({ getChapterDocument: vi.fn(async () => doc(BODY)) });
    const panel = new EditPanel({ api, onSelectionActions });
    document.body.append(panel.element);
    await panel.load("c1");
    const wysiwyg = (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
    vi.spyOn(wysiwyg, "selectionEdges").mockReturnValue({ first: edge, last: edge });
    return { panel, wysiwyg };
  }
  const popup = () => document.querySelector<HTMLElement>(".format-popup");
  const shown = () => popup() !== null && !popup()!.hidden;

  it("offers the selection's actions once the mouse is released over selected text", async () => {
    const onSelectionActions = vi.fn();
    const { panel } = await opened(onSelectionActions);
    selectInPanel(panel, 1, 4);

    panel.element.querySelector("p")!.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));

    await vi.waitFor(() => expect(onSelectionActions).toHaveBeenCalledTimes(1));
    expect(onSelectionActions.mock.calls[0][0]).toMatchObject({ text: "One", followingText: " two three." });
  });

  it("offers nothing when the mouse is released with nothing selected", async () => {
    const onSelectionActions = vi.fn();
    const { panel } = await opened(onSelectionActions);
    selectInPanel(panel, 2, 2);

    panel.element.querySelector("p")!.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
    await new Promise((resolve) => setTimeout(resolve, 10));

    expect(onSelectionActions).not.toHaveBeenCalled();
  });

  it("offers the selection's actions half a second after the last Shift-arrow", async () => {
    const onSelectionActions = vi.fn();
    const { panel } = await opened(onSelectionActions);
    vi.useFakeTimers();
    try {
      selectInPanel(panel, 1, 4);
      const pm = panel.element.querySelector(".ProseMirror")!;
      pm.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", shiftKey: true, bubbles: true }));
      vi.advanceTimersByTime(300);
      pm.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", shiftKey: true, bubbles: true }));
      vi.advanceTimersByTime(499);
      expect(onSelectionActions).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(onSelectionActions).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the popup's rows and runs the chosen button", async () => {
    const { panel } = await opened();
    selectInPanel(panel, 1, 4);
    const run = vi.fn();

    panel.openSelectionPopup(rows, run);

    expect(shown()).toBe(true);
    popup()!.querySelector("button")!.click();
    expect(run).toHaveBeenCalledWith(rows[0][0]);
    expect(shown()).toBe(false);
  });

  it("closes the popup when the selection changes", async () => {
    const { panel } = await opened();
    selectInPanel(panel, 1, 4);
    panel.openSelectionPopup(rows, vi.fn());

    selectInPanel(panel, 5, 5);

    expect(shown()).toBe(false);
  });

  it("closes the popup when the editor scrolls, on a switch to raw, and when a chapter loads", async () => {
    const { panel } = await opened();
    const reopen = () => {
      selectInPanel(panel, 1, 4);
      panel.openSelectionPopup(rows, vi.fn());
      expect(shown()).toBe(true);
    };

    reopen();
    panel.element.querySelector(".edit-scroll")!.dispatchEvent(new Event("scroll"));
    expect(shown()).toBe(false);

    reopen();
    panel.setMode("raw");
    expect(shown()).toBe(false);
    panel.setMode("wysiwyg");

    reopen();
    await panel.load("c1");
    expect(shown()).toBe(false);
  });
});
