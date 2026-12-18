import type { ApiClient } from "../api/client";
import { reportError } from "../log";
import type { EditPanel } from "./editPanel";

export interface RememberedPovDeps {
  api: Pick<ApiClient, "getPovResults">;
  editPanel: Pick<EditPanel, "currentChapter" | "paragraphTexts" | "setPovProblems">;
  onMessage: (text: string) => void;
}

/** Mark the open chapter's point-of-view problems that the server remembers, in place of the marks on show. */
export async function showRememberedPov({ api, editPanel, onMessage }: RememberedPovDeps): Promise<void> {
  const chapterId = editPanel.currentChapter();
  if (chapterId === null) {
    return;
  }
  const texts = editPanel.paragraphTexts();
  try {
    const { paragraphs } = await api.getPovResults(chapterId, texts);
    if (editPanel.currentChapter() !== chapterId) {
      return;
    }
    const problemsByText = new Map(texts.map((text, index) => [text, paragraphs[index]?.problems]));
    editPanel.setPovProblems((text) => problemsByText.get(text));
  } catch (error) {
    reportError("Point-of-view marks", error, onMessage);
  }
}
