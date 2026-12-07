/**
 * The forms for an existing chapter's attributes. The rules are specified in
 * `README_markdown_editor_ui.md` under "Attributes".
 */

import type { CharacterAttributes } from "../api/types";
import { AGE_WARNING, chosenGender, form, genderSelect, labelled, textInput, typedAge } from "./formFields";
import { openModal } from "./modals";

export interface ChapterAttributes {
  title: string;
  pov: string;
}

/** Ask for a manuscript chapter's title and POV character, starting from *current*; null when cancelled. */
export async function openChapterAttributesDialog(
  current: ChapterAttributes,
  warning: string | null,
): Promise<ChapterAttributes | null> {
  const title = textInput("chapter-title", current.title);
  const pov = textInput("chapter-pov", current.pov);
  const confirmed = await openForm("Attributes", [labelled("Title", title), labelled("POV character", pov)], warning);
  return confirmed ? { title: title.value.trim(), pov: pov.value.trim() } : null;
}

/** Ask who a character is, starting from *current*; null when cancelled. */
export async function openCharacterAttributesDialog(
  current: CharacterAttributes,
  warning: string | null,
): Promise<CharacterAttributes | null> {
  const firstName = textInput("character-first-name", current.first_name);
  const middleNames = textInput("character-middle-names", current.middle_names.join(", "));
  const surname = textInput("character-surname", current.surname);
  const nicknames = textInput("character-nicknames", current.nicknames.join(", "));
  const age = textInput("character-age", current.age === null ? "" : String(current.age));
  age.inputMode = "numeric";
  const location = textInput("character-location", current.location);
  const gender = genderSelect("character-gender", current.gender);
  const fields = [
    labelled("First name", firstName),
    labelled("Middle names (separated by commas)", middleNames),
    labelled("Surname", surname),
    labelled("Nicknames (separated by commas)", nicknames),
    labelled("Age", age),
    labelled("Location", location),
    labelled("Gender", gender),
  ];
  let shownWarning = warning;
  while (await openForm("Character attributes", fields, shownWarning)) {
    const years = typedAge(age);
    if (years !== undefined) {
      return {
        first_name: firstName.value.trim(),
        middle_names: commaSeparated(middleNames.value),
        surname: surname.value.trim(),
        nicknames: commaSeparated(nicknames.value),
        age: years,
        location: location.value.trim(),
        gender: chosenGender(gender),
      };
    }
    shownWarning = AGE_WARNING;
  }
  return null;
}

async function openForm(title: string, fields: HTMLElement[], warning: string | null): Promise<boolean> {
  const value = await openModal({
    title,
    body: form(fields, warning, "modal-warning"),
    buttons: [
      { label: "Cancel", value: "cancel" },
      { label: "OK", value: "confirm", primary: true },
    ],
  });
  return value === "confirm";
}

function commaSeparated(text: string): string[] {
  return text
    .split(",")
    .map((name) => name.trim())
    .filter((name) => name !== "");
}
