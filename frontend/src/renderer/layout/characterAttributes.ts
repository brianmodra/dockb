import type { ApiClient } from "../api/client";
import type { CharacterAttributes } from "../api/types";
import { reportError } from "../log";
import { openCharacterAttributesDialog } from "./attributesDialogs";
import type { EditPanel } from "./editPanel";
import { confirmModal } from "./modals";

export interface CharacterAttributesOptions {
  api: Pick<ApiClient, "getCharacterAttributes" | "saveCharacterAttributes">;
  editor: EditPanel;
  onMessage?: (text: string) => void;
}

/**
 * Save the unsaved front matter of *chapterId*, if it is the one in the editor and
 * the writer agrees to; false when it is still unsaved. A form starts from the stored attributes and replaces
 * the front matter, so it would drop what the writer typed there.
 */
export async function ensureFrontMatterSaved(chapterId: string, editor: EditPanel): Promise<boolean> {
  if (editor.currentChapter() !== chapterId || !editor.hasUnsavedFrontMatter()) {
    return true;
  }
  const confirmed = await confirmModal({
    title: "Unsaved front matter",
    message: "The chapter's front matter has unsaved changes. Save the chapter first?",
    confirmLabel: "Save",
  });
  return confirmed && (await editor.save()) !== null;
}

/** Let the writer change who the character of *chapterId* is, and save it at once. */
export async function editCharacterAttributes(chapterId: string, options: CharacterAttributesOptions): Promise<void> {
  const { api, editor, onMessage } = options;
  if (!(await ensureFrontMatterSaved(chapterId, editor))) {
    return;
  }
  let attributes: CharacterAttributes;
  try {
    attributes = await api.getCharacterAttributes(chapterId);
  } catch (error) {
    reportError("Character attributes", error, onMessage);
    return;
  }
  let warning: string | null = null;
  for (;;) {
    const entered = await openCharacterAttributesDialog(attributes, warning);
    if (entered === null) {
      return;
    }
    try {
      const { content } = await api.saveCharacterAttributes(chapterId, entered);
      editor.showSavedFrontMatter(chapterId, content);
      onMessage?.("Character attributes saved.");
      return;
    } catch (error) {
      attributes = entered;
      warning = reportError("Character attributes", error, onMessage);
    }
  }
}
