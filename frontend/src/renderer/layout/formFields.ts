/** The labelled fields the new chapter, new character and attributes dialogs are built from. */

export type Gender = "male" | "female";

export function textInput(testid: string, value: string): HTMLInputElement {
  const input = document.createElement("input");
  input.className = "modal-input";
  input.dataset.testid = testid;
  input.type = "text";
  input.value = value;
  return input;
}

export function genderSelect(testid: string, value: Gender | null): HTMLSelectElement {
  const select = document.createElement("select");
  select.className = "modal-input";
  select.dataset.testid = testid;
  for (const [gender, label] of [
    ["", ""],
    ["male", "Male"],
    ["female", "Female"],
  ]) {
    const option = document.createElement("option");
    option.value = gender;
    option.textContent = label;
    select.append(option);
  }
  select.value = value ?? "";
  return select;
}

export function chosenGender(select: HTMLSelectElement): Gender | null {
  return select.value === "male" || select.value === "female" ? select.value : null;
}

export const AGE_WARNING = "Age must be a whole number";

/** The typed age, null when it is blank, or undefined when it is not a whole number. */
export function typedAge(input: HTMLInputElement): number | null | undefined {
  const text = input.value.trim();
  if (text === "") {
    return null;
  }
  return /^\d+$/.test(text) ? Number(text) : undefined;
}

export function labelled(text: string, control: HTMLElement): HTMLElement {
  const label = document.createElement("label");
  label.className = "modal-field-label";
  label.textContent = text;
  label.append(control);
  return label;
}

/** The *fields* with the first one focused, and *warning* below them when there is one. */
export function form(fields: HTMLElement[], warning: string | null, warningTestid: string): HTMLElement {
  const body = document.createElement("div");
  body.append(...fields);
  if (warning !== null) {
    const warningLine = document.createElement("div");
    warningLine.className = "modal-warning";
    warningLine.dataset.testid = warningTestid;
    warningLine.textContent = warning;
    body.append(warningLine);
  }
  const first = fields[0]?.querySelector<HTMLElement>("input, select");
  queueMicrotask(() => first?.focus());
  return body;
}
