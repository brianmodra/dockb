import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiClient } from "../src/renderer/api/client";
import { ApiError } from "../src/renderer/api/http";
import type { PovProblem } from "../src/renderer/api/types";
import { ChapterPovAnalysis } from "../src/renderer/layout/analysePov";
import type { PovProblemsFor } from "../src/renderer/layout/wysiwyg";

const headHop: PovProblem = { start: 0, end: 2, problem: "Head hop", explanation: "He cannot know.", ignored: false };
const COMMAND = "/analyse-chapter-pov";

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.restoreAllMocks();
});

/** Each is too long to share a batch with another. */
const [A, B, C] = ["a", "b", "c"].map((letter) => letter.repeat(5000));

function setup(texts: string[], openings: boolean[] = texts.map(() => false)) {
  const chapter = { id: "ch-1" as string | null, texts, mode: "wysiwyg" as "raw" | "wysiwyg" };
  const marks = new Map<string, PovProblem[]>();
  const api = {
    analysePov: vi.fn<ApiClient["analysePov"]>(async (_chapterId, paragraphs) => ({
      paragraphs: paragraphs.map((): PovProblem[] => []),
    })),
  };
  const messages: string[] = [];
  const analysis = new ChapterPovAnalysis({
    api,
    editPanel: {
      currentChapter: () => chapter.id,
      getMode: () => chapter.mode,
      paragraphTexts: () => chapter.texts,
      scenesOpened: () => openings,
      setPovProblems: (problemsFor: PovProblemsFor) => {
        for (const text of chapter.texts) {
          const problems = problemsFor(text);
          if (problems !== undefined) {
            marks.set(text, problems);
          }
        }
      },
    },
    onMessage: (text) => messages.push(text),
  });
  const sent = (): Array<[string[], string]> => api.analysePov.mock.calls.map(([, paragraphs, preceding]) => [paragraphs, preceding]);
  return { chapter, marks, api, messages, analysis, sent };
}

describe(COMMAND, () => {
  it("sends every paragraph that has text, however often it is run", async () => {
    const { analysis, sent } = setup(["a", "", "b", " ", "c"]);

    await analysis.run();
    await analysis.run();

    expect(sent()).toEqual([
      [["a", "b", "c"], ""],
      [["a", "b", "c"], ""],
    ]);
  });

  it("says which paragraphs of each batch open a scene", async () => {
    const [x, y] = ["x".repeat(1500), "y".repeat(1500)];
    const { analysis, api } = setup([x, "", "a", y, "b"], [false, false, true, false, true]);

    await analysis.run();

    expect(api.analysePov.mock.calls.map(([, paragraphs, , starts]) => [paragraphs.length, starts])).toEqual([
      [2, [1]],
      [2, [1]],
    ]);
  });

  it("splits the chapter at 2,000 characters without ever splitting a paragraph", async () => {
    const [x, y, z, huge] = ["x".repeat(1200), "y".repeat(800), "z", "h".repeat(2500)];
    const { analysis, sent } = setup([x, y, z, huge, "end"]);

    await analysis.run();

    expect(sent()).toEqual([
      [[x, y], ""],
      [[z], y],
      [[huge], z],
      [["end"], huge],
    ]);
  });

  it("marks each batch as it arrives", async () => {
    const { analysis, api, marks } = setup([A, B]);
    const marksBeforeEachBatch: string[][] = [];
    api.analysePov.mockImplementation(async () => {
      marksBeforeEachBatch.push([...marks.keys()]);
      return { paragraphs: [[headHop]] };
    });

    await analysis.run();

    expect(marksBeforeEachBatch).toEqual([[], [A]]);
    expect([...marks]).toEqual([
      [A, [headHop]],
      [B, [headHop]],
    ]);
  });

  it("says how much it is analysing and then how many problems it found, without the ignored ones", async () => {
    const { analysis, api, messages } = setup([A, B]);
    api.analysePov
      .mockResolvedValueOnce({ paragraphs: [[headHop, { ...headHop, ignored: true }]] })
      .mockResolvedValueOnce({ paragraphs: [[headHop, headHop]] });

    await analysis.run();

    expect(messages).toEqual([
      "Analysing the point of view of 2 paragraphs.",
      "Found 3 point-of-view problems in the chapter. Point at a purple underline to read about it.",
    ]);
  });

  it("says so when it finds no problem", async () => {
    const { analysis, messages } = setup(["a"]);

    await analysis.run();

    expect(messages.at(-1)).toBe("Found no point-of-view problems in the chapter.");
  });

  it("sends nothing from a chapter without text", async () => {
    const { analysis, api, messages } = setup(["", " "]);

    await analysis.run();

    expect(api.analysePov).not.toHaveBeenCalled();
    expect(messages).toEqual(["The chapter has no text to analyse."]);
  });

  it("finishes a chapter that is no longer open without marking the one that is", async () => {
    const { analysis, api, chapter, marks, messages } = setup([A, B]);
    api.analysePov.mockImplementation(async () => {
      chapter.id = "ch-2";
      return { paragraphs: [[headHop]] };
    });

    await analysis.run();

    expect(api.analysePov.mock.calls.map(([chapterId]) => chapterId)).toEqual(["ch-1", "ch-1"]);
    expect(marks.size).toBe(0);
    expect(messages.at(-1)).toBe("Found 2 point-of-view problems in the chapter that was open before.");
  });

  it("keeps what it found before a failure and says how far it got", async () => {
    const { analysis, api, marks, messages } = setup([A, B, C]);
    api.analysePov.mockResolvedValueOnce({ paragraphs: [[headHop]] }).mockRejectedValueOnce(new Error("boom"));

    await analysis.run();

    expect([...marks.keys()]).toEqual([A]);
    expect(messages.slice(1)).toEqual([
      "Analyse point of view: boom",
      "Analysed 1 of 3 paragraphs. Running /analyse-chapter-pov again starts from the first one.",
    ]);
  });

  it("asks for a perspective when the document has none", async () => {
    const { analysis, api, messages } = setup(["a"]);
    api.analysePov.mockRejectedValue(new ApiError(409, "no_narrative_perspective"));

    await analysis.run();

    expect(messages.slice(1)).toEqual(["Choose a narrative perspective for this document in Settings → Document first."]);
  });

  it("refuses a second run while one is going, and allows one after it, even after a failure", async () => {
    const { analysis, api, messages } = setup(["a"]);
    let fail: (error: Error) => void = () => {};
    api.analysePov.mockImplementationOnce(() => new Promise((_resolve, reject) => (fail = reject)));
    const first = analysis.run();
    await vi.waitFor(() => expect(api.analysePov).toHaveBeenCalledTimes(1));

    await analysis.run();
    expect(messages.at(-1)).toBe("A chapter's point of view is already being analysed.");
    expect(api.analysePov).toHaveBeenCalledTimes(1);

    fail(new Error("boom"));
    await first;
    await analysis.run();
    expect(api.analysePov).toHaveBeenCalledTimes(2);
  });

  it("needs an open chapter in the WYSIWYG view", async () => {
    const { analysis, api, chapter, messages } = setup(["a"]);
    chapter.mode = "raw";
    await analysis.run();
    chapter.id = null;
    await analysis.run();

    expect(messages).toEqual(["Switch to the WYSIWYG view to analyse point of view.", "Open a chapter to analyse it."]);
    expect(api.analysePov).not.toHaveBeenCalled();
  });
});
