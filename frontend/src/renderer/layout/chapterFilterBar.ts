import { createListFilterIcon } from "./listFilterIcon";
import { createXIcon } from "./searchIcons";

/** How the chapter list is filtered: by POV character, by mentioned character, by speaking character, by where a character's voice wavers, by words in the text, or not at all. */
export type ChapterFilterMethod = "" | "pov" | "mentions" | "spoken" | "voice" | "word";

export interface ChapterFilterBarOptions {
  onFilter: (method: ChapterFilterMethod, name: string) => void;
}

const METHODS: Array<[ChapterFilterMethod, string]> = [
  ["", ""],
  ["pov", "POV"],
  ["mentions", "Mentions"],
  ["spoken", "Spoken"],
  ["voice", "Voice"],
  ["word", "Word"],
];

/** The bar across the top of the chapter column: a method pulldown, a character name box, and the Filter chapters and clear icon buttons. */
export class ChapterFilterBar {
  readonly element: HTMLElement;

  private readonly method: HTMLSelectElement;
  private readonly name: HTMLInputElement;

  constructor(options: ChapterFilterBarOptions) {
    this.element = document.createElement("div");
    this.element.className = "chapter-filter-bar";
    this.element.dataset.testid = "chapter-filter-bar";

    this.method = document.createElement("select");
    this.method.className = "chapter-filter-method";
    this.method.dataset.testid = "chapter-filter-method";
    this.method.setAttribute("aria-label", "Filter by");
    for (const [value, label] of METHODS) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      this.method.append(option);
    }

    this.name = document.createElement("input");
    this.name.type = "text";
    this.name.className = "chapter-filter-name";
    this.name.dataset.testid = "chapter-filter-name";
    this.name.setAttribute("aria-label", "Character name");

    const apply = document.createElement("button");
    apply.type = "button";
    apply.className = "chapter-filter-apply";
    apply.dataset.testid = "chapter-filter-apply";
    apply.title = "Filter chapters";
    apply.setAttribute("aria-label", "Filter chapters");
    apply.append(createListFilterIcon());

    const clear = document.createElement("button");
    clear.type = "button";
    clear.className = "chapter-filter-apply";
    clear.dataset.testid = "chapter-filter-clear";
    clear.title = "Clear the filter";
    clear.setAttribute("aria-label", "Clear the filter");
    clear.append(createXIcon());
    clear.addEventListener("click", () => options.onFilter("", ""));

    const report = (): void => options.onFilter(this.method.value as ChapterFilterMethod, this.name.value);
    apply.addEventListener("click", report);
    this.name.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        report();
      }
    });

    this.element.append(this.method, this.name, apply, clear);
  }

  /** Show *method* and *name* in the bar. */
  set(method: ChapterFilterMethod, name: string): void {
    this.method.value = method;
    this.name.value = name;
  }

  /** Blank both the method and the name. */
  clear(): void {
    this.set("", "");
  }
}
