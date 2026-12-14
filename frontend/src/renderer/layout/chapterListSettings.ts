import type { ChapterListField } from "../api/types";
import { openModal } from "./modals";

const FIELD_LABELS: Array<[ChapterListField, string]> = [
  ["pov", "POV"],
  ["word_count", "Word count"],
  ["percentage", "Percentage"],
];

/** Ask which values the chapter list shows after each title; null when cancelled. */
export function openChapterListSettings(current: ChapterListField[]): Promise<ChapterListField[] | null> {
  const body = document.createElement("div");
  body.className = "modal-fields";
  const checkboxes = FIELD_LABELS.map(([field, text]) => {
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.dataset.testid = `chapter-list-field-${field}`;
    checkbox.checked = current.includes(field);
    const label = document.createElement("label");
    label.className = "modal-field-label";
    label.append(checkbox, document.createTextNode(text));
    body.append(label);
    return [field, checkbox] as const;
  });
  return openModal({
    title: "Chapter list",
    body,
    buttons: [
      { label: "Cancel", value: "cancel" },
      { label: "Done", value: "done", primary: true },
    ],
  }).then((value) =>
    value === "done" ? checkboxes.filter(([, checkbox]) => checkbox.checked).map(([field]) => field) : null,
  );
}
