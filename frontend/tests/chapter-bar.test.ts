import { EditorView } from "@codemirror/view";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChapterBar } from "../src/renderer/layout/chapterBar";
import { EditPanel } from "../src/renderer/layout/editPanel";

const RAW_IS_OFF = "Change user settings to enable raw markdown mode.";
const CHAPTER = '---\nid: c1\ntitle: Opening\npov: Karakas\n---\n\n<span data-par-id="p1">\nOne two.\n</span>';

function tab(root: HTMLElement, name: string): HTMLButtonElement {
  return root.querySelector<HTMLButtonElement>(`[data-testid='chapter-tab-${name}']`)!;
}

function selectedTabs(root: HTMLElement): string[] {
  return Array.from(root.querySelectorAll<HTMLElement>("[role='tab'][aria-selected='true']"), (button) => button.dataset.testid!);
}

function rightClick(target: Element): MouseEvent {
  const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
  target.dispatchEvent(event);
  return event;
}

async function openPanel(): Promise<EditPanel> {
  const answer = { content: CHAPTER, summary: null, warnings: [] };
  const panel = new EditPanel({ api: { getChapterDocument: async () => answer, saveChapterDocument: async () => answer } });
  document.body.append(panel.element);
  await panel.load("c1");
  return panel;
}

afterEach(() => document.body.replaceChildren());

describe("the chapter bar's tabs", () => {
  it("puts the raw tab and then the Aa tab before the chapter's title", () => {
    const { element } = new ChapterBar();
    expect(Array.from(element.querySelectorAll<HTMLElement>("[role='tab']"), (button) => button.dataset.testid).slice(0, 2)).toEqual([
      "chapter-tab-raw",
      "chapter-tab-wysiwyg",
    ]);
    expect(element.firstElementChild!.getAttribute("role")).toBe("tablist");
    expect((element.lastElementChild as HTMLElement).dataset.testid).toBe("chapter-header");
    expect(tab(element, "raw").querySelector("svg rect")).not.toBeNull();
    expect(tab(element, "wysiwyg").querySelector("svg")).not.toBeNull();
    expect(tab(element, "wysiwyg").querySelector("svg rect")).toBeNull();
  });

  it("starts on Aa and highlights only the tab selected", () => {
    const bar = new ChapterBar();
    expect(selectedTabs(bar.element)).toEqual(["chapter-tab-wysiwyg"]);
    bar.select("raw");
    expect(selectedTabs(bar.element)).toEqual(["chapter-tab-raw"]);
  });

  it("reports the tab clicked and leaves the highlight to whoever changes the mode", () => {
    const bar = new ChapterBar();
    bar.onTab = vi.fn();
    bar.setRawMarkdownEnabled(true);
    tab(bar.element, "raw").click();
    expect(bar.onTab).toHaveBeenCalledWith("raw");
    expect(selectedTabs(bar.element)).toEqual(["chapter-tab-wysiwyg"]);
  });

  it("keeps the raw tab off, saying where to turn it on, until raw markdown is enabled", () => {
    const bar = new ChapterBar();
    bar.onTab = vi.fn();
    const raw = tab(bar.element, "raw");
    expect([raw.disabled, raw.title, raw.getAttribute("aria-label")]).toEqual([true, RAW_IS_OFF, RAW_IS_OFF]);
    raw.click();
    expect(bar.onTab).not.toHaveBeenCalled();

    bar.setRawMarkdownEnabled(true);
    expect([raw.disabled, raw.title]).toEqual([false, "Switch editor to raw markdown mode"]);
    bar.setRawMarkdownEnabled(false);
    expect([raw.disabled, raw.title]).toEqual([true, RAW_IS_OFF]);
  });
});

describe("the chapter bar in the edit panel", () => {
  it("sits above the scrolled text, which no longer holds the title or the word count", async () => {
    const panel = await openPanel();
    const scroll = panel.element.querySelector<HTMLElement>(".edit-scroll")!;
    expect((panel.element.firstElementChild as HTMLElement).dataset.testid).toBe("chapter-bar");
    expect(panel.element.firstElementChild!.nextElementSibling).toBe(scroll);
    expect(scroll.querySelector("[data-testid='chapter-header']")).toBeNull();
    expect(scroll.textContent).not.toContain("This chapter contains");
  });

  it("stays in view in raw mode, with the raw tab highlighted", async () => {
    const panel = await openPanel();
    panel.setMode("raw");
    const header = panel.element.querySelector<HTMLElement>("[data-testid='chapter-header']")!;
    expect(header.hidden).toBe(false);
    expect(header.textContent).toBe("Opening, from the point of view of KarakasThis chapter contains 2 words.");
    expect(selectedTabs(panel.element)).toEqual(["chapter-tab-raw"]);
    panel.setMode("wysiwyg");
    expect(selectedTabs(panel.element)).toEqual(["chapter-tab-wysiwyg"]);
  });

  it("wraps long lines in raw mode without changing the text", async () => {
    const panel = await openPanel();
    panel.setMode("raw");
    expect(panel.element.querySelector("[data-testid='edit-raw'] .cm-content")!.classList).toContain("cm-lineWrapping");
    expect(panel.content()).toBe(CHAPTER);
  });

  it.each([
    ["plain text", "wysiwyg", ".ProseMirror p"],
    ["raw text", "raw", ".cm-line"],
    ["the margin", "wysiwyg", ".edit-scroll"],
    ["the bar", "wysiwyg", ".chapter-bar"],
  ] as const)("keeps the browser's own menu away on a right-click on %s", async (_name, mode, selector) => {
    const panel = await openPanel();
    panel.setMode(mode);
    // jsdom has no layout to find the text under the pointer with.
    const raw = EditorView.findFromDOM(panel.element.querySelector<HTMLElement>("[data-testid='edit-raw']")!)!;
    raw.posAtCoords = (() => null) as never;
    expect(rightClick(panel.element.querySelector(selector)!).defaultPrevented).toBe(true);
  });

  it("leaves the search box the browser's menu, which pastes into it", async () => {
    const panel = await openPanel();
    expect(rightClick(panel.element.querySelector("[data-testid='editor-search-input']")!).defaultPrevented).toBe(false);
  });

  it("asks for the mode of the tab clicked", async () => {
    const panel = await openPanel();
    panel.onModeChosen = vi.fn();
    panel.setRawMarkdownEnabled(true);
    tab(panel.element, "raw").click();
    expect(panel.onModeChosen).toHaveBeenCalledWith("raw");
  });

  it("empties when the chapter is closed", async () => {
    const panel = await openPanel();
    panel.clear();
    expect(panel.element.querySelector("[data-testid='chapter-header']")!.textContent).toBe("");
  });
});
