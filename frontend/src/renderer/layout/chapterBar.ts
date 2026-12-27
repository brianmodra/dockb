import { characterHeaderText, frontMatterFields, manuscriptHeaderParts } from "./characterHeader";
import { createALargeSmallIcon, createMarkdownIcon } from "./modeIcons";

export type Mode = "wysiwyg" | "raw";
export type ChapterTab = Mode | "preview";

const WYSIWYG_TOOLTIP = "Switch editor to WYSIWYG";
const RAW_TOOLTIP = "Switch editor to raw markdown mode";
const PREVIEW_TOOLTIP = "Preview the chapter as it is exported";
const RAW_MARKDOWN_DISABLED_TOOLTIP = "Change user settings to enable raw markdown mode.";

/** The line above the editor's text: the tabs that choose its view, then what the open chapter is and its word count. */
export class ChapterBar {
  readonly element: HTMLElement;
  /** Hears the tab clicked. `select` highlights it, once the view has changed. */
  onTab?: (tab: ChapterTab) => void;

  private readonly tabs: Record<ChapterTab, HTMLButtonElement>;
  private readonly tabList: HTMLElement;
  private readonly header: HTMLElement;
  private templateSelect: HTMLSelectElement | null = null;
  private wordCount: HTMLElement | null = null;

  constructor() {
    this.tabs = {
      raw: this.buildTab("raw", createMarkdownIcon()),
      wysiwyg: this.buildTab("wysiwyg", createALargeSmallIcon()),
      preview: this.buildTab("preview", document.createTextNode("Preview")),
    };
    describeTab(this.tabs.wysiwyg, WYSIWYG_TOOLTIP);
    this.tabList = document.createElement("div");
    this.tabList.className = "chapter-tabs";
    this.tabList.setAttribute("role", "tablist");
    this.tabList.append(this.tabs.raw, this.tabs.wysiwyg, this.tabs.preview);

    this.header = document.createElement("div");
    this.header.className = "chapter-header";
    this.header.dataset.testid = "chapter-header";
    this.header.setAttribute("contenteditable", "false");

    this.element = document.createElement("div");
    this.element.className = "chapter-bar";
    this.element.dataset.testid = "chapter-bar";
    this.element.append(this.tabList, this.header);
    this.select("wysiwyg");
    this.setRawMarkdownEnabled(false);
  }

  /** Put the preview's template pulldown beside the tabs, where it shows only while the preview is selected. */
  addTemplateSelect(templateSelect: HTMLSelectElement): void {
    this.templateSelect = templateSelect;
    templateSelect.hidden = true;
    this.tabList.after(templateSelect);
  }

  select(selected: ChapterTab): void {
    if (this.templateSelect !== null) {
      this.templateSelect.hidden = selected !== "preview";
    }
    for (const [name, button] of Object.entries(this.tabs)) {
      button.setAttribute("aria-selected", String(name === selected));
    }
  }

  setRawMarkdownEnabled(enabled: boolean): void {
    this.tabs.raw.disabled = !enabled;
    describeTab(this.tabs.raw, enabled ? RAW_TOOLTIP : RAW_MARKDOWN_DISABLED_TOOLTIP);
  }

  /** Turn the Preview tab off, saying why, or on when *reason* is null. */
  setPreviewUnavailable(reason: string | null): void {
    this.tabs.preview.disabled = reason !== null;
    this.tabs.preview.title = reason ?? PREVIEW_TOOLTIP;
  }

  /** Show a character's name parts, or a manuscript chapter's title, point of view and word count; nothing for null. */
  showChapter(canonicalText: string | null, wordCount: number): void {
    this.wordCount = null;
    if (canonicalText === null) {
      this.header.replaceChildren();
      return;
    }
    const fields = frontMatterFields(canonicalText);
    const identity = textSpan("chapter-header__identity", "");
    this.header.replaceChildren(identity);
    if (fields.category === "Character") {
      identity.textContent = characterHeaderText(fields);
      return;
    }
    const { title, pov } = manuscriptHeaderParts(fields);
    identity.append(textSpan("chapter-header__title", title));
    if (pov !== null) {
      identity.append(", ", textSpan("chapter-header__pov", pov));
    }
    this.wordCount = textSpan("chapter-header__word-count", "");
    this.header.append(this.wordCount);
    this.setWordCount(wordCount);
  }

  setWordCount(count: number): void {
    if (this.wordCount !== null) {
      this.wordCount.textContent = `This chapter contains ${count} words.`;
    }
  }

  private buildTab(name: ChapterTab, content: Node): HTMLButtonElement {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chapter-tab";
    button.dataset.testid = `chapter-tab-${name}`;
    button.setAttribute("role", "tab");
    button.append(content);
    button.addEventListener("click", () => this.onTab?.(name));
    return button;
  }
}

function describeTab(button: HTMLButtonElement, text: string): void {
  button.title = text;
  button.setAttribute("aria-label", text);
}

function textSpan(className: string, text: string): HTMLSpanElement {
  const span = document.createElement("span");
  span.className = className;
  span.textContent = text;
  return span;
}
