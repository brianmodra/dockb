import type { ApiClient } from "../api/client";
import { reportError } from "../log";
import type { EditPanel } from "./editPanel";

export interface AnalyseChapterDeps {
  api: Pick<ApiClient, "analyseChapter">;
  editPanel: Pick<EditPanel, "currentChapter" | "isDirty" | "isLocked" | "lockWhile" | "save">;
  onMessage: (text: string) => void;
  /** The server's mentions and speakers have changed. */
  onAnalysed: () => void;
}

/** The `/analyse-chapter-mentions` command: save the open chapter, then keep it locked while the server judges it afresh. */
export async function analyseOpenChapter({ api, editPanel, onMessage, onAnalysed }: AnalyseChapterDeps): Promise<void> {
  const chapterId = editPanel.currentChapter();
  if (chapterId === null) {
    onMessage("Open a chapter to analyse it.");
    return;
  }
  if (editPanel.isLocked()) {
    onMessage("This chapter is already being analysed.");
    return;
  }
  if (editPanel.isDirty() && (await editPanel.save()) === null) {
    return;
  }
  onMessage("Analysing the chapter. It is read-only until this finishes.");
  try {
    const { complete } = await editPanel.lockWhile(chapterId, () => api.analyseChapter(chapterId));
    onMessage(
      complete
        ? "Chapter analysed."
        : "Chapter analysed, but the model did not judge every paragraph. The server tries those again in about 5 minutes.",
    );
    onAnalysed();
  } catch (error) {
    reportError("Analyse chapter", error, onMessage);
  }
}
