import { afterEach, describe, expect, it, vi } from "vitest";
import { EditorView } from "@codemirror/view";
import { TextSelection } from "prosemirror-state";
import type { ChapterListRow, DocumentContentResponse } from "../src/renderer/api/types";
import { EditPanel } from "../src/renderer/layout/editPanel";
import type { WysiwygView } from "../src/renderer/layout/wysiwyg";

const CHAPTER = [
  '<span data-par-id="p1">\nThe cat sat.\n</span>',
  '<span data-par-id="p2">\nA catalogue and a bobcat.\n</span>',
  '<span data-par-id="p3">\nOne last CAT left.\n</span>',
].join("\n\n");

const OTHER_CHAPTER = '<span data-par-id="q1">\nAnother cat.\n</span>';

function response(content: string): DocumentContentResponse {
  return { content, summary: null, warnings: [] };
}

async function openPanel(): Promise<EditPanel> {
  const panel = new EditPanel({
    api: {
      getChapterDocument: vi.fn(async (id: string) => response(id === "c1" ? CHAPTER : OTHER_CHAPTER)),
      saveChapterDocument: vi.fn(async (_id: string, content: string) => response(content)),
    },
  });
  document.body.append(panel.element);
  await panel.load("c1");
  return panel;
}

function byId<T extends HTMLElement>(testId: string): T {
  return document.querySelector<T>(`[data-testid='${testId}']`)!;
}

const input = (): HTMLInputElement => byId("editor-search-input");
const up = (): HTMLButtonElement => byId("editor-search-previous");
const down = (): HTMLButtonElement => byId("editor-search-next");

function type(words: string): void {
  input().focus();
  input().value = words;
  input().dispatchEvent(new Event("input"));
}

function search(words: string): void {
  type(words);
  byId("editor-search-apply").click();
}

function pressEnter(): void {
  input().dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
}

function marked(): string[] {
  return Array.from(document.querySelectorAll("[data-testid='edit-wysiwyg'] .search-words"), (node) => node.textContent ?? "");
}

function innerView(panel: EditPanel): WysiwygView["view"] {
  return (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg.view;
}

/** The text from the caret to the end of its paragraph. */
function textAtCaret(panel: EditPanel): string {
  const { $head } = innerView(panel).state.selection;
  return $head.parent.textContent.slice($head.parentOffset);
}

function moveCaret(panel: EditPanel, by: number): void {
  const view = innerView(panel);
  view.dispatch(view.state.tr.setSelection(TextSelection.create(view.state.doc, view.state.selection.head + by)));
}

function steps(): [boolean, boolean] {
  return [!up().disabled, !down().disabled];
}

/** Report every marked word as scrolled out of sight, or back in view. */
function setWordsOffScreen(offScreen: boolean): void {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    const isWord = this.classList.contains("search-words");
    return isWord && offScreen ? new DOMRect(0, 900, 10, 10) : new DOMRect(0, 0, 100, 100);
  });
  byId("edit-panel").querySelector(".edit-scroll")!.dispatchEvent(new Event("scroll"));
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

describe("editor search", () => {
  it("sits under the text with a label, a box, and the search, up, down and clear buttons in that order", async () => {
    const panel = await openPanel();

    const bar = panel.element.lastElementChild as HTMLElement;
    expect(bar.dataset.testid).toBe("editor-search");
    expect(bar.textContent).toBe("Search");
    expect(input().size).toBe(20);
    expect(input().labels?.[0].textContent).toBe("Search");
    expect(Array.from(bar.querySelectorAll("button"), (button) => button.dataset.testid)).toEqual([
      "editor-search-apply",
      "editor-search-previous",
      "editor-search-next",
      "editor-search-clear",
    ]);
    expect(bar.querySelectorAll("button > svg")).toHaveLength(4);
    expect(bar.querySelector("[data-testid='editor-search-clear'] > svg.x-icon")).not.toBeNull();
    expect(steps()).toEqual([false, false]);
  });

  it("marks every match by the Word filter's rule and puts the caret at the first", async () => {
    const panel = await openPanel();

    search("cat");

    expect(marked()).toEqual(["cat", "catalogue", "CAT"]);
    expect(textAtCaret(panel)).toBe("cat sat.");
    expect(innerView(panel).state.selection.empty).toBe(true);
    expect(innerView(panel).dom.contains(document.activeElement)).toBe(true);
    expect(steps()).toEqual([false, true]);
  });

  it("matches several words as a run of word starts", async () => {
    const panel = await openPanel();

    search("la ca");

    expect(marked()).toEqual(["last CAT"]);
    expect(textAtCaret(panel)).toBe("last CAT left.");
    expect(steps()).toEqual([false, false]);
  });

  it("searches when Enter is pressed in the box", async () => {
    await openPanel();
    type("cat");

    pressEnter();

    expect(marked()).toHaveLength(3);
  });

  it("says Not found, keeps focus in the box and drops the earlier marks", async () => {
    await openPanel();
    search("cat");

    search("zebra");

    expect(byId("editor-search-message").textContent).toBe("Not found.");
    expect(document.activeElement).toBe(input());
    expect(marked()).toEqual([]);
    expect(steps()).toEqual([false, false]);

    input().dispatchEvent(new Event("input"));
    expect(byId("editor-search-message").textContent).toBe("");
  });

  it("clears the text, the marks and the other buttons when X is pressed", async () => {
    await openPanel();
    search("cat");
    down().click();

    byId("editor-search-clear").click();

    expect(input().value).toBe("");
    expect(marked()).toEqual([]);
    expect(byId<HTMLButtonElement>("editor-search-apply").disabled).toBe(true);
    expect(steps()).toEqual([false, false]);
    expect(document.activeElement).toBe(input());
  });

  it("clears Not found when X is pressed", async () => {
    await openPanel();
    search("zebra");

    byId("editor-search-clear").click();

    expect(byId("editor-search-message").textContent).toBe("");
  });

  it("enables the search button only while there are words to search for", async () => {
    await openPanel();
    const apply = byId<HTMLButtonElement>("editor-search-apply");
    expect(apply.disabled).toBe(true);

    type("cat");
    expect(apply.disabled).toBe(false);
    type("  ");
    expect(apply.disabled).toBe(true);
  });

  it("clears the search when Enter is pressed in a blank box, without saying Not found", async () => {
    await openPanel();
    search("cat");

    type("  ");
    pressEnter();

    expect(marked()).toEqual([]);
    expect(byId("editor-search-message").textContent).toBe("");
    expect(steps()).toEqual([false, false]);
  });

  it("steps down to the last match and back up to the first", async () => {
    const panel = await openPanel();
    search("cat");

    down().click();
    expect(textAtCaret(panel)).toBe("catalogue and a bobcat.");
    expect(steps()).toEqual([true, true]);
    down().click();
    expect(textAtCaret(panel)).toBe("CAT left.");
    expect(steps()).toEqual([true, false]);
    up().click();
    up().click();
    expect(textAtCaret(panel)).toBe("cat sat.");
    expect(steps()).toEqual([false, true]);
    expect(innerView(panel).dom.contains(document.activeElement)).toBe(true);
  });

  it("goes back up to the first word once the caret has moved past it", async () => {
    const panel = await openPanel();
    search("cat");
    moveCaret(panel, 1);
    expect(steps()).toEqual([false, true]);

    moveCaret(panel, 4);
    expect(steps()).toEqual([true, true]);
    up().click();

    expect(textAtCaret(panel)).toBe("cat sat.");
  });

  it("goes down into a word the caret was moved before", async () => {
    const panel = await openPanel();
    search("cat");
    moveCaret(panel, -2);
    expect(steps()).toEqual([false, true]);

    down().click();

    expect(textAtCaret(panel)).toBe("cat sat.");
  });

  it("keeps down disabled past the last word, where up returns to it", async () => {
    const panel = await openPanel();
    search("last");
    moveCaret(panel, 6);
    expect(steps()).toEqual([true, false]);

    up().click();

    expect(textAtCaret(panel)).toBe("last CAT left.");
  });

  it("lets up and down return to the word the caret is in once it is scrolled out of sight", async () => {
    const panel = await openPanel();
    search("last");
    expect(steps()).toEqual([false, false]);

    setWordsOffScreen(true);
    expect(steps()).toEqual([true, true]);

    const scrollIntoView = vi.fn();
    HTMLElement.prototype.scrollIntoView = scrollIntoView;
    up().click();
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    expect(textAtCaret(panel)).toBe("last CAT left.");
    setWordsOffScreen(false);
    expect(steps()).toEqual([false, false]);
  });

  it("follows the text as it is edited and keeps its marks through a save", async () => {
    const panel = await openPanel();
    search("cat");
    const view = innerView(panel);

    view.dispatch(view.state.tr.insertText(" Cats", view.state.doc.content.size - 1));
    expect(marked()).toEqual(["cat", "catalogue", "CAT", "Cats"]);
    await panel.save();

    expect(marked()).toHaveLength(4);
  });

  it("belongs to one chapter: opening another clears it", async () => {
    const panel = await openPanel();
    search("cat");

    await panel.open("c2");

    expect(marked()).toEqual([]);
    expect(steps()).toEqual([false, false]);
  });

  it("leaves the Word filter's marks alone", async () => {
    const panel = await openPanel();
    panel.highlightFilteredWords("sat");

    search("cat");
    byId("editor-search-clear").click();

    expect(document.querySelector(".filtered-words")?.textContent).toBe("sat");
  });

  it("searches the raw view too", async () => {
    // jsdom has no layout, and CodeMirror measures the text it scrolls to.
    Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
    const panel = await openPanel();
    panel.setMode("raw");

    search("cat");

    const raw = EditorView.findFromDOM(byId("edit-raw"))!;
    const caretText = (): string => raw.state.doc.sliceString(raw.state.selection.main.head).split("\n")[0];
    expect(raw.dom.querySelectorAll(".search-words").length).toBeGreaterThan(0);
    expect(caretText()).toBe("cat sat.");
    expect(steps()).toEqual([false, true]);
    down().click();
    expect(caretText()).toBe("catalogue and a bobcat.");
    up().click();
    expect(steps()).toEqual([false, true]);
  });

  it("offers the raw match at the caret again when its own row of a wrapped line is out of sight", async () => {
    Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
    const panel = await openPanel();
    panel.setMode("raw");
    search("cat");
    const raw = EditorView.findFromDOM(byId("edit-raw"))!;
    Object.defineProperty(raw.scrollDOM, "clientHeight", { value: 100 });
    raw.scrollDOM.getBoundingClientRect = () => new DOMRect(0, 0, 300, 100);
    const rowAt = (top: number): void => {
      raw.coordsAtPos = () => ({ left: 0, right: 0, top, bottom: top + 20 });
      raw.scrollDOM.dispatchEvent(new Event("scroll"));
    };

    rowAt(150);
    expect(steps()).toEqual([true, true]);
    rowAt(50);
    expect(steps()).toEqual([false, true]);
  });

  describe("for a character's name", () => {
    const NAMED_CHAPTER = [
      '<span data-par-id="p1" data-mentions="Jael Karakas">\nHe saw <span character="Jael Karakas">the captain</span> at the gate.\n</span>',
      '<span data-par-id="p2">\nJael waved from Jaeltown to Jay.\n</span>',
      '<span data-par-id="p3">\n<span character="Mira Stone">Mira</span> stayed.\n</span>',
    ].join("\n\n");
    const CHARACTERS: ChapterListRow[] = [
      { id: "k1", title: "Jael Karakas", act: "", index: 0, category: "Character", first_name: "Jael", surname: "Karakas", nicknames: ["Jay"] },
      { id: "k2", title: "Mira Stone", act: "", index: 1, category: "Character", first_name: "Mira", surname: "Stone", nicknames: [] },
    ];

    async function openNamedPanel(): Promise<EditPanel> {
      const panel = new EditPanel({
        api: {
          getChapterDocument: vi.fn(async () => response(NAMED_CHAPTER)),
          saveChapterDocument: vi.fn(async (_id: string, content: string) => response(content)),
        },
      });
      panel.searchCharacters = () => CHARACTERS;
      document.body.append(panel.element);
      await panel.load("c1");
      return panel;
    }

    it("marks the character's spans and every whole word of their names", async () => {
      await openNamedPanel();

      search("jay");

      expect(marked()).toEqual(["the captain", "Jael", "Jay"]);
      expect(byId("editor-search-message").textContent).toBe("");
    });

    it("searches as before for a word that names no character", async () => {
      await openNamedPanel();

      search("jae");

      expect(marked()).toEqual(["Jael", "Jaeltown"]);
    });

    it("searches as before for more than one word", async () => {
      await openNamedPanel();

      search("Jael waved");

      expect(marked()).toEqual(["Jael waved"]);
    });

    it("marks the spans and names in the raw view, but not the markup", async () => {
      Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
      const panel = await openNamedPanel();
      panel.setMode("raw");

      search("Karakas");

      const raw = EditorView.findFromDOM(byId("edit-raw"))!;
      const rawMarked = Array.from(raw.dom.querySelectorAll(".search-words"), (node) => node.textContent);
      expect(rawMarked).toEqual(["the captain", "Jael", "Jay"]);
    });
  });

  it("is disabled while no chapter is open", async () => {
    const panel = await openPanel();
    expect(input().disabled).toBe(false);

    panel.clear();

    expect(input().disabled).toBe(true);
    expect(byId<HTMLButtonElement>("editor-search-clear").disabled).toBe(true);
    expect(byId<HTMLButtonElement>("editor-search-apply").disabled).toBe(true);
    expect(panel.focusSearch()).toBe(false);
  });
});
