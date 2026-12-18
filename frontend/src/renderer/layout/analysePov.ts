import type { ApiClient } from "../api/client";
import { ApiError } from "../api/http";
import type { PovProblem } from "../api/types";
import { reportError } from "../log";
import type { EditPanel } from "./editPanel";
import type { AppLayout } from "./layout";
import type { ResponseObject } from "./responseArea";

export interface AnalyseParagraphDeps {
  api: Pick<ApiClient, "analysePov">;
  editPanel: Pick<EditPanel, "currentChapter" | "getMode" | "caretParagraph" | "paragraphTexts" | "setPovProblems">;
  layout: Pick<AppLayout, "beginResponse" | "cancelResponse" | "showResponse" | "pushMessage">;
}

const NO_PERSPECTIVE_STATUS = 409;

/** The `/analyse-pov` command: mark and list where the caret's paragraph breaks the document's narrative perspective. */
export async function analyseCaretParagraph({ api, editPanel, layout }: AnalyseParagraphDeps): Promise<void> {
  const chapterId = editPanel.currentChapter();
  if (chapterId === null) {
    layout.pushMessage("Open a chapter to analyse it.");
    return;
  }
  if (editPanel.getMode() === "raw") {
    layout.pushMessage("Switch to the WYSIWYG view to analyse point of view.");
    return;
  }
  const paragraph = editPanel.caretParagraph();
  if (paragraph === null) {
    layout.pushMessage("Put the cursor in a paragraph to analyse it.");
    return;
  }
  const { text, preceding } = paragraph;
  layout.beginResponse();
  try {
    const [problems] = (await api.analysePov(chapterId, [text], preceding)).paragraphs;
    if (editPanel.currentChapter() !== chapterId) {
      layout.cancelResponse();
      return;
    }
    const edited = !editPanel.paragraphTexts().includes(text);
    editPanel.setPovProblems((candidate) => (candidate === text ? problems : undefined));
    layout.showResponse([
      ...(edited ? [{ text: "The paragraph was edited while it was being analysed, so nothing is marked." }] : []),
      ...problemLines(problems),
    ]);
  } catch (error) {
    layout.cancelResponse();
    reportPovError(error, (message) => layout.pushMessage(message));
  }
}

function problemLines(problems: PovProblem[]): ResponseObject[] {
  if (problems.length === 0) {
    return [{ text: "No point-of-view problems found in this paragraph." }];
  }
  return problems.map(({ problem, explanation }) => ({ text: `${problem}: ${explanation}` }));
}

function reportPovError(error: unknown, onMessage: (text: string) => void): void {
  if (error instanceof ApiError && error.status === NO_PERSPECTIVE_STATUS) {
    onMessage("Choose a narrative perspective for this document in Settings → Document first.");
    return;
  }
  reportError("Analyse point of view", error, onMessage);
}
