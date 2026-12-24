export interface Choice {
  value: string;
  label: string;
}

export interface MultipleChoice {
  element: HTMLElement;
  /** What is ticked, in the order offered; empty means everything. */
  chosen(): string[];
}

const MOST_NAMES_IN_SUMMARY = 3;

/** A drop-down list of tick boxes, whose closed face says what is chosen, or "All" when nothing is. */
export function multipleChoice(title: string, testid: string, choices: Choice[]): MultipleChoice {
  const element = document.createElement("details");
  element.className = "usage-choice";
  const summary = document.createElement("summary");
  summary.className = "modal-input";
  summary.dataset.testid = `${testid}-summary`;
  const list = document.createElement("div");
  list.className = "usage-choice-list";

  const boxes = choices.map(({ value, label }) => {
    const box = tickBox(label, `${testid}-${value}`, false);
    list.append(box.element);
    return { value, label, input: box.input };
  });
  const ticked = (): typeof boxes => boxes.filter(({ input }) => input.checked);

  const describe = (): void => {
    const names = ticked().map(({ label }) => label);
    const chosen = names.length > MOST_NAMES_IN_SUMMARY ? `${names.length} chosen` : names.join(", ");
    summary.textContent = `${title}: ${chosen || "All"}`;
  };
  describe();
  list.addEventListener("change", describe);

  document.addEventListener("pointerdown", (event) => {
    if (!element.contains(event.target as Node)) {
      element.open = false;
    }
  });
  element.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      element.open = false;
      summary.focus();
    }
  });

  element.append(summary, list);
  return { element, chosen: () => ticked().map(({ value }) => value) };
}

export function tickBox(label: string, testid: string, checked: boolean): { element: HTMLElement; input: HTMLInputElement } {
  const element = document.createElement("label");
  element.className = "usage-tick";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.dataset.testid = testid;
  input.checked = checked;
  element.append(input, label);
  return { element, input };
}
