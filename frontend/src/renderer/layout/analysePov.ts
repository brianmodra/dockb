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

export interface AnalyseChapterPovDeps {
  api: Pick<ApiClient, "analysePov" | "getPovResults">;
  editPanel: Pick<EditPanel, "currentChapter" | "getMode" | "paragraphTexts" | "setPovProblems">;
  onMessage: (text: string) => void;
}

const NO_PERSPECTIVE_STATUS = 409;
const BATCH_CHARS = 8_000;

/** The `/analyse-pov` command: mark and list where the caret's paragraph breaks the document's narrative perspective. */
export async function analyseCaretParagraph({ api, editPanel, layout }: AnalyseParagraphDeps): Promise<void> {
  const chapterId = chapterToAnalyse(editPanel, (message) => layout.pushMessage(message));
  if (chapterId === null) {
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

/**
 * The `/analyse-chapter-pov` command: mark where the open chapter breaks the document's narrative perspective,
 * asking the model only about paragraphs it has not judged.
 *
 * The writer can go on editing, or open another chapter, while it runs: the server remembers every answer, so
 * the chapter shows them when it is opened again.
 */
export class ChapterPovAnalysis {
  private running = false;

  constructor(private readonly deps: AnalyseChapterPovDeps) {}

  async run(): Promise<void> {
    const { editPanel, onMessage } = this.deps;
    if (this.running) {
      onMessage("A chapter's point of view is already being analysed.");
      return;
    }
    const chapterId = chapterToAnalyse(editPanel, onMessage);
    if (chapterId === null) {
      return;
    }
    this.running = true;
    try {
      await this.analyse(chapterId);
    } catch (error) {
      reportPovError(error, onMessage);
    } finally {
      this.running = false;
    }
  }

  private async analyse(chapterId: string): Promise<void> {
    const { api, editPanel, onMessage } = this.deps;
    const texts = editPanel.paragraphTexts();
    const known = (await api.getPovResults(chapterId, texts)).paragraphs;
    const batches = unanalysedBatches(texts.map((text, index) => ({ text, analysed: known[index].analysed })));
    const total = batches.reduce((count, batch) => count + batch.texts.length, 0);
    let problemCount = known.reduce((count, { analysed, problems }) => count + (analysed ? problems.length : 0), 0);
    if (total > 0) {
      onMessage(`Analysing the point of view of ${counted(total, "paragraph")}.`);
    }
    let done = 0;
    for (const batch of batches) {
      try {
        const { paragraphs } = await api.analysePov(chapterId, batch.texts, batch.preceding);
        problemCount += paragraphs.flat().length;
        if (editPanel.currentChapter() === chapterId) {
          const problemsByText = new Map(batch.texts.map((text, index) => [text, paragraphs[index]]));
          editPanel.setPovProblems((text) => problemsByText.get(text));
        }
      } catch (error) {
        reportPovError(error, onMessage);
        if (done > 0) {
          onMessage(`Analysed ${done} of ${counted(total, "paragraph")}. Run /analyse-chapter-pov again for the rest.`);
        }
        return;
      }
      done += batch.texts.length;
    }
    const stillOpen = editPanel.currentChapter() === chapterId;
    onMessage(
      [
        ...(total === 0 ? ["Every paragraph was already analysed."] : []),
        `Found ${counted(problemCount, "point-of-view problem")} in the chapter${stillOpen ? "" : " that was open before"}.`,
        ...(stillOpen && problemCount > 0 ? ["Point at a purple underline to read about it."] : []),
      ].join(" "),
    );
  }
}

interface PovBatch {
  texts: string[];
  preceding: string;
}

/** The paragraphs not analysed, in runs of neighbours of at most `BATCH_CHARS`, unless one paragraph alone is longer. */
function unanalysedBatches(paragraphs: Array<{ text: string; analysed: boolean }>): PovBatch[] {
  const batches: PovBatch[] = [];
  let open: PovBatch | null = null;
  let openChars = 0;
  let preceding = "";
  for (const { text, analysed } of paragraphs.filter((paragraph) => paragraph.text.trim() !== "")) {
    if (analysed) {
      open = null;
    } else {
      if (open === null || openChars + text.length > BATCH_CHARS) {
        open = { texts: [], preceding };
        openChars = 0;
        batches.push(open);
      }
      open.texts.push(text);
      openChars += text.length;
    }
    preceding = text;
  }
  return batches;
}

function counted(count: number, noun: string): string {
  return `${count === 0 ? "no" : count} ${noun}${count === 1 ? "" : "s"}`;
}

/** The open chapter, or null once the writer is told why it cannot be analysed. */
function chapterToAnalyse(
  editPanel: Pick<EditPanel, "currentChapter" | "getMode">,
  onMessage: (text: string) => void,
): string | null {
  const chapterId = editPanel.currentChapter();
  if (chapterId === null) {
    onMessage("Open a chapter to analyse it.");
    return null;
  }
  if (editPanel.getMode() === "raw") {
    onMessage("Switch to the WYSIWYG view to analyse point of view.");
    return null;
  }
  return chapterId;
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
