import { createChevronDownIcon, createChevronUpIcon, createSearchIcon, createXIcon } from "./searchIcons";

export interface EditorSearchBarOptions {
  /** Search the open chapter for the typed words; blank words clear the search. Answers whether anything matched. */
  onSearch: (words: string) => boolean;
  onPrevious: () => void;
  onNext: () => void;
}

/** The bar under the editor's text: the search box, its button, the two step buttons, the clear button, and "Not found.". */
export class EditorSearchBar {
  readonly element: HTMLElement;

  private readonly input: HTMLInputElement;
  private readonly apply: HTMLButtonElement;
  private readonly previous: HTMLButtonElement;
  private readonly next: HTMLButtonElement;
  private readonly clear: HTMLButtonElement;
  private readonly message: HTMLElement;

  constructor(private readonly options: EditorSearchBarOptions) {
    this.element = document.createElement("div");
    this.element.className = "editor-search";
    this.element.dataset.testid = "editor-search";

    this.input = document.createElement("input");
    this.input.type = "text";
    this.input.id = "editor-search-input";
    this.input.size = 20;
    this.input.className = "editor-search-input";
    this.input.dataset.testid = "editor-search-input";
    const label = document.createElement("label");
    label.htmlFor = this.input.id;
    label.textContent = "Search";

    this.apply = searchButton("editor-search-apply", "Search the chapter", createSearchIcon(), () => this.search());
    this.previous = searchButton("editor-search-previous", "Previous match", createChevronUpIcon(), options.onPrevious);
    this.next = searchButton("editor-search-next", "Next match", createChevronDownIcon(), options.onNext);
    this.clear = searchButton("editor-search-clear", "Clear the search", createXIcon(), () => {
      this.input.value = "";
      this.refreshApply();
      this.search();
    });

    this.message = document.createElement("span");
    this.message.className = "editor-search-message";
    this.message.dataset.testid = "editor-search-message";
    this.message.setAttribute("role", "status");

    this.input.addEventListener("input", () => {
      this.clearMessage();
      this.refreshApply();
    });
    this.input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        this.search();
      }
    });

    this.element.append(label, this.input, this.apply, this.previous, this.next, this.clear, this.message);
    this.setEnabled(false);
    this.setSteps(false, false);
  }

  /** Focus the box with its text selected, so typing replaces the last search. */
  focus(): void {
    this.input.focus();
    this.input.select();
  }

  setEnabled(enabled: boolean): void {
    this.input.disabled = !enabled;
    this.clear.disabled = !enabled;
    this.refreshApply();
  }

  private refreshApply(): void {
    this.apply.disabled = this.input.disabled || this.input.value.trim() === "";
  }

  setSteps(hasPrevious: boolean, hasNext: boolean): void {
    this.previous.disabled = !hasPrevious;
    this.next.disabled = !hasNext;
  }

  clearMessage(): void {
    this.message.textContent = "";
  }

  private search(): void {
    const words = this.input.value;
    const found = this.options.onSearch(words);
    this.message.textContent = found || words.trim() === "" ? "" : "Not found.";
    if (!found) {
      this.input.focus();
    }
  }
}

function searchButton(testId: string, title: string, icon: SVGSVGElement, onClick: () => void): HTMLButtonElement {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "editor-search-button";
  button.dataset.testid = testId;
  button.title = title;
  button.setAttribute("aria-label", title);
  button.append(icon);
  button.addEventListener("click", onClick);
  return button;
}
