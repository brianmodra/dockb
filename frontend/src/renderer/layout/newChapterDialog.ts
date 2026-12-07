/**
 * The dialogs that ask for a new chapter's title, or a new character's
 * details. The rules are specified in `README_markdown_editor_ui.md` under
 * "New chapter and New character".
 */

import { AGE_WARNING, chosenGender, form, genderSelect, labelled, textInput, typedAge, type Gender } from "./formFields";
import { openModal } from "./modals";

const WARNING_TESTID = "new-chapter-warning";

export interface NewCharacterDetails {
  title: string;
  first_name: string;
  surname: string;
  age: number | null;
  location: string;
  gender: Gender | null;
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
      body: form([labelled("Title", input)], warning, WARNING_TESTID),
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
  const gender = genderSelect("new-character-gender", null);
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
        WARNING_TESTID,
      ),
      buttons: createButtons(),
    });
    if (value !== "create") {
      return null;
    }
    const title = characterTitle(firstName.value, surname.value);
    const years = typedAge(age);
    if (!title) {
      warning = "A first name or surname is required";
    } else if (years === undefined) {
      warning = AGE_WARNING;
    } else {
      return {
        title,
        first_name: firstName.value.trim(),
        surname: surname.value.trim(),
        age: years,
        location: location.value.trim(),
        gender: chosenGender(gender),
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
