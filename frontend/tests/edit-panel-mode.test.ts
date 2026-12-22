import { EditorView } from "@codemirror/view";
import { TextSelection } from "prosemirror-state";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DocumentContentResponse } from "../src/renderer/api/types";
import { EditPanel, type EditPanelApi } from "../src/renderer/layout/editPanel";
import type { WysiwygView } from "../src/renderer/layout/wysiwyg";

function doc(content: string): DocumentContentResponse {
  return { content, summary: null };
}

function fakeApi(): EditPanelApi {
  return {
    getChapterDocument: vi.fn(async (): Promise<DocumentContentResponse> => doc("")),
    saveChapterDocument: vi.fn(
      async (_id: string, content: string): Promise<DocumentContentResponse> => doc(content),
    ),
  };
}

function rawHostOf(panel: EditPanel): HTMLElement {
  return panel.element.querySelector<HTMLElement>("[data-testid='edit-raw']")!;
}

function wysiwygHostOf(panel: EditPanel): HTMLElement {
  return panel.element.querySelector<HTMLElement>("[data-testid='edit-wysiwyg']")!;
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("EditPanel mode switching", () => {
  it("starts in wysiwyg mode with the raw view hidden", () => {
    const panel = new EditPanel({ api: fakeApi() });
    document.body.append(panel.element);

    expect(wysiwygHostOf(panel).hidden).toBe(false);
    expect(rawHostOf(panel).hidden).toBe(true);
  });

  it("shows the raw view and hides the wysiwyg view in raw mode", () => {
    const panel = new EditPanel({ api: fakeApi() });
    document.body.append(panel.element);

    panel.setMode("raw");

    expect(rawHostOf(panel).hidden).toBe(false);
    expect(wysiwygHostOf(panel).hidden).toBe(true);
  });

  it("toggling to raw then back preserves the loaded text", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc("extra body"));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setMode("raw");
    panel.setMode("wysiwyg");

    expect(panel.content()).toBe("extra body");
  });

  it("keeps a wysiwyg edit when switching to raw and back", async () => {
    const api = fakeApi();
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setMode("wysiwyg");
    panel.setContent("edited in wysiwyg");
    panel.setMode("raw");
    panel.setMode("wysiwyg");

    expect(panel.content()).toBe("edited in wysiwyg");
  });

  it("shows wysiwyg text in the raw view after switching", async () => {
    const api = fakeApi();
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setMode("wysiwyg");
    panel.setContent("seen in both");
    panel.setMode("raw");

    const rawEditor = panel.element.querySelector<HTMLElement>(".cm-editor")!;
    expect(rawEditor.textContent).toContain("seen in both");
  });

  it("isDirty tracks edits regardless of the active mode", async () => {
    const api = fakeApi();
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setMode("wysiwyg");
    panel.setContent("dirty text");
    expect(panel.isDirty()).toBe(true);

    panel.setMode("raw");
    expect(panel.isDirty()).toBe(true);

    await panel.save();
    expect(panel.isDirty()).toBe(false);
  });

  it("shows the full canonical markup in the raw view when nothing was edited", async () => {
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
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc(canonicalFile));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.setMode("raw");

    const rawEditor = panel.element.querySelector<HTMLElement>(".cm-editor")!;
    expect(rawEditor.textContent).toContain("title: Opening 1");
    expect(rawEditor.textContent).toContain('<span data-par-id="p-1">');
  });
});
describe("EditPanel mention highlight", () => {
  const content = [
    '<span data-par-id="p-1" data-mentions="Jael">',
    '<span character="Jael">Jael</span> waited.',
    "</span>",
    "",
    '<span data-par-id="p-2">',
    "Rain fell.",
    "</span>",
  ].join("\n");

  function highlightedTexts(panel: EditPanel): string[] {
    return Array.from(wysiwygHostOf(panel).querySelectorAll(".mention-highlight")).map(
      (name) => name.textContent ?? "",
    );
  }

  it("highlights the character's name in the loaded chapter", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc(content));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.highlightMentionsOf("Jael");

    expect(highlightedTexts(panel)).toEqual(["Jael"]);
  });

  it("marks the filtered character's mentions in each chapter it opens, and after a switch back from raw", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc(content));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    panel.highlightFilteredMentionsOf("Jael");

    await panel.load("c1");
    const marked = () =>
      Array.from(wysiwygHostOf(panel).querySelectorAll("p.filtered-mention")).map((p) => p.textContent ?? "");
    expect(marked()).toEqual(["Jael waited."]);

    panel.setMode("raw");
    panel.setMode("wysiwyg");
    expect(marked()).toEqual(["Jael waited."]);
  });

  it("keeps the filtered character's mentions through a switch to raw and back with unsaved edits", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc(content));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    panel.highlightFilteredMentionsOf("Jael");
    await panel.load("c1");
    const view = (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg.view;
    view.dispatch(view.state.tr.insertText(" Again.", view.state.doc.content.size - 1));

    panel.setMode("raw");
    expect(panel.content()).toContain('<span data-par-id="p-1" data-mentions="Jael">');
    panel.setMode("wysiwyg");

    const marked = Array.from(wysiwygHostOf(panel).querySelectorAll("p.filtered-mention")).map((p) => p.textContent ?? "");
    expect(marked).toEqual(["Jael waited."]);
  });

  it("highlights nothing in raw mode", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc(content));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    panel.setMode("raw");

    panel.highlightMentionsOf("Jael");
    panel.setMode("wysiwyg");

    expect(highlightedTexts(panel)).toEqual([]);
  });
});

describe("EditPanel filtered speech", () => {
  const content = [
    '<span data-par-id="p-1">',
    '“<span speaker="Jael" utterance="u-1">Go now.</span>” Rain fell.',
    "</span>",
  ].join("\n");

  function marked(panel: EditPanel): string[] {
    return Array.from(wysiwygHostOf(panel).querySelectorAll(".filtered-speech")).map((node) => node.textContent ?? "");
  }

  it("marks the filtered character's words in each chapter it opens, and after a switch back from raw", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc(content));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    panel.highlightFilteredSpeechOf("Jael");

    await panel.load("c1");
    expect(marked(panel)).toEqual(["Go now."]);

    panel.setMode("raw");
    panel.setMode("wysiwyg");
    expect(marked(panel)).toEqual(["Go now."]);
  });
});

describe("EditPanel.appendParagraphs", () => {
  it("adds paragraphs after the loaded text, unsaved", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc("---\nid: c1\ntitle: Tobi\ncategory: Character\n---\n"));
    const onDirtyChange = vi.fn();
    const panel = new EditPanel({ api, onDirtyChange });
    document.body.append(panel.element);
    await panel.load("c1");

    panel.appendParagraphs("Role in Story:\n\nBackground:");

    expect(panel.content()).toContain("Role in Story:");
    expect(panel.content()).toContain("Background:");
    expect(panel.content().indexOf("title: Tobi")).toBeLessThan(panel.content().indexOf("Role in Story:"));
    expect(panel.isDirty()).toBe(true);
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    expect(api.saveChapterDocument).not.toHaveBeenCalled();
  });
});

const CHARACTER_FILE = `---
id: c1
title: Jael
category: Character
surname: Adams
---

<span data-par-id="p1">
Hello.
</span>
`;

describe("EditPanel unsaved front matter", () => {
  async function openWithEditedSurname(): Promise<{ panel: EditPanel; api: EditPanelApi; dirtyStates: boolean[] }> {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc(CHARACTER_FILE));
    const dirtyStates: boolean[] = [];
    const panel = new EditPanel({ api, onDirtyChange: (dirty) => dirtyStates.push(dirty) });
    document.body.append(panel.element);
    panel.setMode("raw");
    await panel.open("c1");
    const from = CHARACTER_FILE.indexOf("Adams");
    EditorView.findFromDOM(rawHostOf(panel))!.dispatch({ changes: { from, to: from + 5, insert: "Smith" } });
    return { panel, api, dirtyStates };
  }

  it("marks the chapter unsaved in raw mode", async () => {
    const { panel, dirtyStates } = await openWithEditedSurname();

    expect(panel.isDirty()).toBe(true);
    expect(dirtyStates.at(-1)).toBe(true);
  });

  it("keeps the chapter unsaved in the wysiwyg view, and the edit on the way back", async () => {
    const { panel, dirtyStates } = await openWithEditedSurname();

    panel.setMode("wysiwyg");
    expect(panel.isDirty()).toBe(true);
    expect(dirtyStates.at(-1)).toBe(true);

    panel.setMode("raw");
    expect(panel.content()).toContain("surname: Smith");
    expect(panel.isDirty()).toBe(true);
  });

  it.each(["raw", "wysiwyg"] as const)("saves the edit before another chapter opens from the %s view", async (mode) => {
    const { panel, api } = await openWithEditedSurname();
    panel.setMode(mode);

    await panel.open("c2");

    expect(api.saveChapterDocument).toHaveBeenCalledWith("c1", expect.stringContaining("surname: Smith"));
    expect(panel.currentChapter()).toBe("c2");
  });

  it("is clean again once saved from the wysiwyg view", async () => {
    const { panel, dirtyStates } = await openWithEditedSurname();
    panel.setMode("wysiwyg");

    await panel.save();

    expect(panel.isDirty()).toBe(false);
    expect(dirtyStates.at(-1)).toBe(false);
  });

  it("leaves a file that is only front matter clean after its pov line is rewritten", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc("---\nid: c1\ntitle: One\n---"));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.open("c1");

    panel.refreshPovLine("Jael");

    expect(panel.isDirty()).toBe(false);
  });
});

describe("EditPanel formatting from a button", () => {
  it("accepts an underline decoration and refuses an unknown one", async () => {
    const api = fakeApi();
    api.getChapterDocument = vi.fn(async () => doc('<span data-par-id="p1">\nHello world.\n</span>\n'));
    const panel = new EditPanel({ api });
    document.body.append(panel.element);
    await panel.load("c1");
    const wysiwyg = (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
    wysiwyg.view.dispatch(wysiwyg.view.state.tr.setSelection(TextSelection.create(wysiwyg.view.state.doc, 1, 6)));

    expect(panel.applyFormat({ changes: { decoration: "blink" } })).toBe(false);
    expect(panel.applyFormat({ changes: { decoration: "underline" } })).toBe(true);
    expect(wysiwyg.content()).toContain('<span style="text-decoration: underline">Hello</span>');
    expect(panel.applyFormat({ toggle: "underline" })).toBe(true);
    expect(wysiwyg.content()).not.toContain("text-decoration");
    expect(panel.applyFormat({ toggle: "blink" })).toBe(false);
  });
});
