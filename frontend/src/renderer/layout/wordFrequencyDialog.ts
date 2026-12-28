import type { CharacterPresence, WordFrequencyEntry, WordFrequencyName, WordFrequencyResponse } from "../api/types";
import { reportError } from "../log";
import { openOverlay, type Overlay } from "./overlay";
import { createListOrderedIcon } from "./searchIcons";

export interface WordFrequencyDialogOptions {
  countWords: (documentId: string) => Promise<WordFrequencyResponse>;
  documentId: () => string | null;
  isOnline: () => boolean;
  /** Find *words* in the manuscript: the writer clicked an entry. */
  onWords: (words: string) => void;
  /** Find the chapters that mention *character*, or in which they speak: the writer clicked one of their counts. */
  onCharacter: (method: "mentions" | "spoken", character: { id: string; title: string }) => void;
  onMessage: (text: string) => void;
}

const NAMES_TAB = 0;
const CHARACTERS_TAB = 1;
const FIRST_PHRASES_TAB = 2;
const TABS = ["Names", "Characters", "1 word", "2 words", "3 words", "4 words", "5 words", "Close together"];
const CLOSE_REPEATS_TAB = TABS.length - 1;

interface Shown {
  overlay: Overlay;
  tabs: HTMLButtonElement[];
  list: HTMLElement;
  again: HTMLButtonElement;
}

/**
 * The names, words and phrases the open document uses most, the words it
 * repeats close together, and the number of paragraphs each character is in. Clicking an entry
 * or Close only hides the dialog: `restoreButton` brings it back as it was,
 * until `forget` drops it with its document.
 */
export class WordFrequencyDialog {
  readonly restoreButton: HTMLButtonElement;

  private shown: Shown | null = null;
  private report: WordFrequencyResponse | null = null;
  private tab = NAMES_TAB;
  private scrollTop = 0;
  /** Counts requests, so an answer for a forgotten document is dropped. */
  private request = 0;

  constructor(private readonly options: WordFrequencyDialogOptions) {
    this.restoreButton = document.createElement("button");
    this.restoreButton.type = "button";
    this.restoreButton.className = "word-frequency-restore";
    this.restoreButton.dataset.testid = "word-frequency-restore";
    this.restoreButton.title = "Show word frequency";
    this.restoreButton.setAttribute("aria-label", "Show word frequency");
    this.restoreButton.append(createListOrderedIcon());
    this.restoreButton.hidden = true;
    this.restoreButton.addEventListener("click", () => this.restore());
  }

  /** Show the dialog and count the open document's words. */
  open(): void {
    const documentId = this.countableDocument();
    if (documentId === null) {
      return;
    }
    if (this.shown === null) {
      this.shown = this.build();
      this.restoreButton.hidden = false;
      this.render();
    } else {
      this.restore();
    }
    void this.count(documentId);
  }

  /** Drop the report, because its document is no longer the open one. */
  forget(): void {
    this.request += 1;
    this.shown?.overlay.close();
    this.shown = null;
    this.report = null;
    this.tab = NAMES_TAB;
    this.scrollTop = 0;
    this.restoreButton.hidden = true;
  }

  private restore(): void {
    if (this.shown === null || this.shown.overlay.element.isConnected) {
      return;
    }
    document.body.append(this.shown.overlay.element);
    // An element loses its scroll position when it leaves the page.
    this.shown.list.scrollTop = this.scrollTop;
  }

  private hide(): void {
    if (this.shown !== null) {
      this.scrollTop = this.shown.list.scrollTop;
      this.shown.overlay.close();
    }
  }

  /** The open document's id, or null after telling the writer why it cannot be counted. */
  private countableDocument(): string | null {
    if (!this.options.isOnline()) {
      this.options.onMessage("Unavailable offline.");
      return null;
    }
    const documentId = this.options.documentId();
    if (documentId === null) {
      this.options.onMessage("Open a document first.");
    }
    return documentId;
  }

  private async count(documentId: string): Promise<void> {
    const request = ++this.request;
    this.setCounting(true);
    try {
      const report = await this.options.countWords(documentId);
      if (request !== this.request) {
        return;
      }
      this.report = report;
      this.scrollTop = 0;
      this.render();
    } catch (error) {
      if (request !== this.request) {
        return;
      }
      reportError("Word frequency", error, this.options.onMessage);
      if (this.report === null) {
        this.forget();
      }
    }
    this.setCounting(false);
  }

  private setCounting(counting: boolean): void {
    if (this.shown !== null) {
      this.shown.again.disabled = counting;
      this.shown.again.textContent = counting ? "Counting…" : "Count again";
    }
  }

  private build(): Shown {
    const overlay = openOverlay({
      title: "Word frequency",
      buttons: [
        { label: "Count again", testId: "word-frequency-again" },
        { label: "Close", testId: "word-frequency-close", primary: true },
      ],
    });
    const tabList = document.createElement("div");
    tabList.className = "word-frequency-tabs";
    tabList.setAttribute("role", "tablist");
    const tabs = TABS.map((label, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "word-frequency-tab";
      button.setAttribute("role", "tab");
      button.textContent = label;
      button.addEventListener("click", () => {
        this.tab = index;
        this.render();
      });
      return button;
    });
    tabs[CLOSE_REPEATS_TAB].title =
      "Words used again within three paragraphs, with the number of uses that have another that close";
    tabList.append(...tabs);

    const list = document.createElement("div");
    list.className = "word-frequency-list";
    list.dataset.testid = "word-frequency-list";
    overlay.body.append(tabList, list);

    const again = overlay.buttons["word-frequency-again"];
    again.addEventListener("click", () => {
      const documentId = this.countableDocument();
      if (documentId !== null) {
        void this.count(documentId);
      }
    });
    overlay.buttons["word-frequency-close"].addEventListener("click", () => this.hide());
    return { overlay, tabs, list, again };
  }

  private render(): void {
    if (this.shown === null) {
      return;
    }
    const { tabs, list } = this.shown;
    tabs.forEach((button, index) => button.setAttribute("aria-selected", String(index === this.tab)));
    list.scrollTop = 0;
    if (this.report === null) {
      list.textContent = "Counting…";
      return;
    }
    if (this.tab === CHARACTERS_TAB) {
      list.replaceChildren(
        this.report.characters.length === 0
          ? "This document has no characters."
          : this.characterTable(this.report.characters),
      );
      return;
    }
    const rows =
      this.tab === NAMES_TAB
        ? this.report.names.map((name) => this.nameRow(name))
        : this.tabEntries(this.report).map((entry) => this.entryButton(entry));
    if (rows.length === 0) {
      list.textContent =
        this.tab === CLOSE_REPEATS_TAB ? "No word is repeated close together." : "Nothing is used twice.";
    } else {
      list.replaceChildren(...rows);
    }
  }

  private tabEntries(report: WordFrequencyResponse): WordFrequencyEntry[] {
    return this.tab === CLOSE_REPEATS_TAB ? report.close_repeats : report.phrases[this.tab - FIRST_PHRASES_TAB];
  }

  private characterTable(characters: CharacterPresence[]): HTMLTableElement {
    const table = document.createElement("table");
    table.className = "word-frequency-characters";
    const header = table.createTHead().insertRow();
    for (const label of ["Character", "Paragraphs", "Mentioned", "Speaks"]) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = label;
      header.append(cell);
    }
    const body = table.createTBody();
    for (const character of characters) {
      const row = body.insertRow();
      row.insertCell().append(this.characterButton(character, "mentions", character.title));
      row.insertCell().textContent = String(character.paragraphs);
      row.insertCell().append(this.characterButton(character, "mentions", String(character.mentioned)));
      row.insertCell().append(this.characterButton(character, "spoken", String(character.speaks)));
    }
    return table;
  }

  private characterButton(character: CharacterPresence, method: "mentions" | "spoken", label: string): HTMLButtonElement {
    const { character_id: id, title } = character;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.title = method === "mentions" ? `Show the chapters that mention ${title}` : `Show the chapters ${title} speaks in`;
    button.disabled = (method === "mentions" ? character.mentioned : character.speaks) === 0;
    button.addEventListener("click", () => {
      this.hide();
      this.options.onCharacter(method, { id, title });
    });
    return button;
  }

  /** A name's one form, or its total above each of its forms. */
  private nameRow(name: WordFrequencyName): HTMLElement {
    if (name.forms.length === 1 && name.forms[0].text === name.name) {
      return this.entryButton(name.forms[0]);
    }
    const row = document.createElement("div");
    const total = document.createElement("div");
    total.className = "word-frequency-total";
    total.append(...textAndCount({ text: name.name, count: name.count }));
    const forms = document.createElement("div");
    forms.className = "word-frequency-forms";
    forms.append(...name.forms.map((form) => this.entryButton(form)));
    row.append(total, forms);
    return row;
  }

  private entryButton(entry: WordFrequencyEntry): HTMLButtonElement {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "word-frequency-entry";
    button.dataset.testid = "word-frequency-entry";
    button.title = "Show the chapters that use this";
    button.append(...textAndCount(entry));
    button.addEventListener("click", () => {
      this.hide();
      this.options.onWords(entry.text);
    });
    return button;
  }
}

function textAndCount(entry: WordFrequencyEntry): HTMLElement[] {
  const text = document.createElement("span");
  text.textContent = entry.text;
  const count = document.createElement("span");
  count.className = "word-frequency-count";
  count.textContent = String(entry.count);
  return [text, count];
}
