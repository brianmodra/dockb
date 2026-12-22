import type { ApiClient } from "../api/client";
import { ApiError } from "../api/http";
import type { PovProblem } from "../api/types";
import { reportError } from "../log";
import type { EditPanel } from "./editPanel";
import { povProblemLines } from "./ignorePov";
import type { AppLayout } from "./layout";

export interface AnalyseParagraphDeps {
  api: Pick<ApiClient, "analysePov">;
  editPanel: Pick<EditPanel, "currentChapter" | "getMode" | "caretParagraph" | "paragraphTexts" | "setPovProblems">;
  layout: Pick<AppLayout, "beginResponse" | "cancelResponse" | "showResponse" | "pushMessage">;
}

export interface AnalyseChapterPovDeps {
  api: Pick<ApiClient, "analysePov">;
  editPanel: Pick<EditPanel, "currentChapter" | "getMode" | "paragraphTexts" | "scenesOpened" | "setPovProblems">;
  onMessage: (text: string) => void;
}

const NO_PERSPECTIVE_STATUS = 409;
/** The model reports far fewer problems for each paragraph when it is sent many at once. */
const BATCH_CHARS = 2_000;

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
  const { text, preceding, opensScene } = paragraph;
  layout.beginResponse();
  try {
    const [problems] = (await api.analysePov(chapterId, [text], preceding, opensScene ? [0] : [])).paragraphs;
    if (editPanel.currentChapter() !== chapterId) {
      layout.cancelResponse();
      return;
    }
    const edited = !editPanel.paragraphTexts().includes(text);
    editPanel.setPovProblems((candidate) => (candidate === text ? problems : undefined));
    layout.showResponse([
      ...(edited ? [{ text: "The paragraph was edited while it was being analysed, so nothing is marked." }] : []),
      ...(problems.length === 0
        ? [{ text: "No point-of-view problems found in this paragraph." }]
        : povProblemLines(chapterId, { text, problems })),
    ]);
  } catch (error) {
    layout.cancelResponse();
    reportPovError(error, (message) => layout.pushMessage(message));
  }
}

/**
 * The `/analyse-chapter-pov` command: mark where the open chapter breaks the document's narrative perspective.
 * It asks about every paragraph, judged before or not, because the writer runs it to have a fresh answer.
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
    const openings = editPanel.scenesOpened();
    const batches = batchesOf(
      texts.map((text, index) => ({ text, opensScene: openings[index] ?? false })).filter(({ text }) => text.trim() !== ""),
    );
    const total = batches.reduce((count, batch) => count + batch.texts.length, 0);
    if (total === 0) {
      onMessage("The chapter has no text to analyse.");
      return;
    }
    onMessage(`Analysing the point of view of ${counted(total, "paragraph")}.`);
    let problemCount = 0;
    let done = 0;
    for (const batch of batches) {
      try {
        const { paragraphs } = await api.analysePov(chapterId, batch.texts, batch.preceding, batch.sceneStarts);
        problemCount += notIgnored(paragraphs.flat());
        if (editPanel.currentChapter() === chapterId) {
          const problemsByText = new Map(batch.texts.map((text, index) => [text, paragraphs[index]]));
          editPanel.setPovProblems((text) => problemsByText.get(text));
        }
      } catch (error) {
        reportPovError(error, onMessage);
        if (done > 0) {
          onMessage(`Analysed ${done} of ${counted(total, "paragraph")}. Running /analyse-chapter-pov again starts from the first one.`);
        }
        return;
      }
      done += batch.texts.length;
    }
    const stillOpen = editPanel.currentChapter() === chapterId;
    onMessage(
      [
        `Found ${counted(problemCount, "point-of-view problem")} in the chapter${stillOpen ? "" : " that was open before"}.`,
        ...(stillOpen && problemCount > 0 ? ["Point at a purple underline to read about it."] : []),
      ].join(" "),
    );
  }
}

interface PovBatch {
  texts: string[];
  preceding: string;
  /** The positions in `texts` of the paragraphs that come straight after a scene break. */
  sceneStarts: number[];
}

/** The paragraphs in order, in batches of at most `BATCH_CHARS`, unless one paragraph alone is longer. */
function batchesOf(paragraphs: Array<{ text: string; opensScene: boolean }>): PovBatch[] {
  const batches: PovBatch[] = [];
  let batchChars = 0;
  paragraphs.forEach(({ text, opensScene }, index) => {
    if (index === 0 || batchChars + text.length > BATCH_CHARS) {
      batches.push({ texts: [], preceding: paragraphs[index - 1]?.text ?? "", sceneStarts: [] });
      batchChars = 0;
    }
    const batch = batches[batches.length - 1];
    if (opensScene) {
      batch.sceneStarts.push(batch.texts.length);
    }
    batch.texts.push(text);
    batchChars += text.length;
  });
  return batches;
}

function notIgnored(problems: PovProblem[]): number {
  return problems.filter((problem) => !problem.ignored).length;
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

function reportPovError(error: unknown, onMessage: (text: string) => void): void {
  if (error instanceof ApiError && error.status === NO_PERSPECTIVE_STATUS) {
    onMessage("Choose a narrative perspective for this document in Settings → Document first.");
    return;
  }
  reportError("Analyse point of view", error, onMessage);
}
