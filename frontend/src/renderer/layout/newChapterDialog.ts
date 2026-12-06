/**
 * The dialogs that ask for a new chapter's title, or a new character's
 * details. The rules are specified in `README_markdown_editor_ui.md` under
 * "New chapter and New character".
 */

import { openModal } from "./modals";

export interface NewCharacterDetails {
  title: string;
  first_name: string;
  surname: string;
  age: number | null;
  location: string;
  gender: "male" | "female" | null;
}

/** The paragraphs a new character's chapter opens with, for the writer to fill in before the first save. */
export const CHARACTER_TEMPLATE = [
  "Role in Story:",
  "Physical Description:",
  "Personality:",
  "Occupation:",
  "Habits/Mannerisms:",
  "Background:",
].join("\n\n");

export function characterTitle(firstName: string, surname: string): string {
  return [firstName.trim(), surname.trim()].filter(Boolean).join(" ");
}

/** Ask for a new chapter's title; null when cancelled. */
export async function openNewChapterDialog(): Promise<string | null> {
  const input = textInput("modal-input", "");
  let warning: string | null = null;
  for (;;) {
    const value = await openModal({
      title: "New chapter",
      body: form([labelled("Title", input)], warning),
      buttons: createButtons(),
    });
    if (value !== "create") {
      return null;
    }
    const title = input.value.trim();
    if (title) {
      return title;
    }
    warning = "A title is required";
  }
}

/** Ask for a new character's names, age, location and gender; null when cancelled. */
export async function openNewCharacterDialog(): Promise<NewCharacterDetails | null> {
  const firstName = textInput("new-character-first-name", "");
  const surname = textInput("new-character-surname", "");
  const age = textInput("new-character-age", "");
  age.inputMode = "numeric";
  const location = textInput("new-character-location", "");
  const gender = genderSelect();
  let warning: string | null = null;
  for (;;) {
    const value = await openModal({
      title: "New character",
      body: form(
        [
          labelled("First name", firstName),
          labelled("Surname", surname),
          labelled("Age", age),
          labelled("Location", location),
          labelled("Gender", gender),
        ],
        warning,
      ),
      buttons: createButtons(),
    });
    if (value !== "create") {
      return null;
    }
    const title = characterTitle(firstName.value, surname.value);
    const typedAge = age.value.trim();
    if (!title) {
      warning = "A first name or surname is required";
    } else if (typedAge && !/^\d+$/.test(typedAge)) {
      warning = "Age must be a whole number";
    } else {
      return {
        title,
        first_name: firstName.value.trim(),
        surname: surname.value.trim(),
        age: typedAge ? Number(typedAge) : null,
        location: location.value.trim(),
        gender: gender.value === "male" || gender.value === "female" ? gender.value : null,
      };
    }
  }
}

function createButtons(): { label: string; value: string; primary?: boolean }[] {
  return [
    { label: "Cancel", value: "cancel" },
    { label: "Create", value: "create", primary: true },
  ];
}

function textInput(testid: string, value: string): HTMLInputElement {
  const input = document.createElement("input");
  input.className = "modal-input";
  input.dataset.testid = testid;
  input.type = "text";
  input.value = value;
  return input;
}

function genderSelect(): HTMLSelectElement {
  const select = document.createElement("select");
  select.className = "modal-input";
  select.dataset.testid = "new-character-gender";
  for (const [value, label] of [
    ["", ""],
    ["male", "Male"],
    ["female", "Female"],
  ]) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.append(option);
  }
  return select;
}

function labelled(text: string, control: HTMLElement): HTMLElement {
  const label = document.createElement("label");
  label.className = "modal-field-label";
  label.textContent = text;
  label.append(control);
  return label;
}

function form(fields: HTMLElement[], warning: string | null): HTMLElement {
  const body = document.createElement("div");
  body.append(...fields);
  if (warning !== null) {
    const warningLine = document.createElement("div");
    warningLine.className = "modal-warning";
    warningLine.dataset.testid = "new-chapter-warning";
    warningLine.textContent = warning;
    body.append(warningLine);
  }
  const first = fields[0]?.querySelector<HTMLElement>("input, select");
  queueMicrotask(() => first?.focus());
  return body;
}
