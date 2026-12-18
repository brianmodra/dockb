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

/** A chapter of *texts*, of which *known* were judged before, each with the problems given. */
function setup(texts: string[], known: Record<string, PovProblem[]> = {}) {
  const chapter = { id: "ch-1" as string | null, texts, mode: "wysiwyg" as "raw" | "wysiwyg" };
  const marks = new Map<string, PovProblem[]>();
  const api = {
    getPovResults: vi.fn(async (_chapterId: string, paragraphs: string[]) => ({
      paragraphs: paragraphs.map((text) => ({ analysed: text in known || text.trim() === "", problems: known[text] ?? [] })),
    })),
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
  it("sends each run of paragraphs not yet analysed, with the paragraph before it", async () => {
    const { analysis, api, sent } = setup(["a", "b", "c", "d", "e"], { a: [], d: [headHop] });

    await analysis.run();

    expect(api.getPovResults).toHaveBeenCalledWith("ch-1", ["a", "b", "c", "d", "e"]);
    expect(sent()).toEqual([
      [["b", "c"], "a"],
      [["e"], "d"],
    ]);
  });

  it("neither sends a blank paragraph nor ends a run at it", async () => {
    const { analysis, sent } = setup(["a", "", "b", " ", "c"], { a: [] });

    await analysis.run();

    expect(sent()).toEqual([[["b", "c"], "a"]]);
  });

  it("splits a run at 8,000 characters without ever splitting a paragraph", async () => {
    const [x, y, z, huge] = ["x".repeat(5000), "y".repeat(3000), "z", "h".repeat(9000)];
    const { analysis, sent } = setup([x, y, z, huge, "end"]);

    await analysis.run();

    expect(sent()).toEqual([
      [[x, y], ""],
      [[z], y],
      [[huge], z],
      [["end"], huge],
    ]);
  });

  it("marks each batch as it arrives and leaves the other paragraphs alone", async () => {
    const { analysis, api, marks } = setup(["a", "b", "c"], { b: [] });
    const marksBeforeEachBatch: string[][] = [];
    api.analysePov.mockImplementation(async () => {
      marksBeforeEachBatch.push([...marks.keys()]);
      return { paragraphs: [[headHop]] };
    });

    await analysis.run();

    expect(marksBeforeEachBatch).toEqual([[], ["a"]]);
    expect([...marks]).toEqual([
      ["a", [headHop]],
      ["c", [headHop]],
    ]);
  });

  it("says how much it is analysing and then how many problems the chapter has, old and new", async () => {
    const { analysis, api, messages } = setup(["a", "b", "c"], { a: [headHop] });
    api.analysePov.mockResolvedValue({ paragraphs: [[headHop, headHop], []] });

    await analysis.run();

    expect(messages).toEqual([
      "Analysing the point of view of 2 paragraphs.",
      "Found 3 point-of-view problems in the chapter. Point at a purple underline to read about it.",
    ]);
  });

  it("leaves ignored problems out of the count", async () => {
    const ignored = { ...headHop, ignored: true };
    const { analysis, api, messages } = setup(["a", "b"], { a: [headHop, ignored] });
    api.analysePov.mockResolvedValue({ paragraphs: [[ignored]] });

    await analysis.run();

    expect(messages.at(-1)).toContain("Found 1 point-of-view problem in the chapter.");
  });

  it("sends nothing when every paragraph is analysed", async () => {
    const { analysis, api, messages } = setup(["a"], { a: [] });

    await analysis.run();

    expect(api.analysePov).not.toHaveBeenCalled();
    expect(messages).toEqual(["Every paragraph was already analysed. Found no point-of-view problems in the chapter."]);
  });

  it("finishes a chapter that is no longer open without marking the one that is", async () => {
    const { analysis, api, chapter, marks, messages } = setup(["a", "b", "c"], { b: [] });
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
    const { analysis, api, marks, messages } = setup(["a", "b", "c", "d"], { b: [] });
    api.analysePov.mockResolvedValueOnce({ paragraphs: [[headHop]] }).mockRejectedValueOnce(new Error("boom"));

    await analysis.run();

    expect([...marks.keys()]).toEqual(["a"]);
    expect(messages.slice(1)).toEqual([
      "Analyse point of view: boom",
      "Analysed 1 of 3 paragraphs. Run /analyse-chapter-pov again for the rest.",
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
    expect(api.getPovResults).not.toHaveBeenCalled();
  });
});
