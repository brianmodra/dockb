import { afterEach, expect, it, vi } from "vitest";
import type { PovProblem, PovResultsResponse } from "../src/renderer/api/types";
import { showRememberedPov } from "../src/renderer/layout/rememberedPov";
import type { PovProblemsFor } from "../src/renderer/layout/wysiwyg";

const headHop: PovProblem = { start: 0, end: 7, problem: "Head hop", explanation: "He cannot know.", ignored: false };

afterEach(() => {
  vi.restoreAllMocks();
});

function setup(chapterId: string | null = "ch-1") {
  const state = { chapterId, shown: null as PovProblemsFor | null };
  const getPovResults = vi.fn(
    async (): Promise<PovResultsResponse> => ({
      paragraphs: [
        { analysed: false, problems: [headHop] },
        { analysed: true, problems: [] },
      ],
    }),
  );
  const onMessage = vi.fn();
  const show = (): Promise<void> =>
    showRememberedPov({
      api: { getPovResults },
      editPanel: {
        currentChapter: () => state.chapterId,
        paragraphTexts: () => ["He ran.", "She hid."],
        setPovProblems: (problemsFor) => {
          state.shown = problemsFor;
        },
      },
      onMessage,
    });
  return { state, getPovResults, onMessage, show };
}

it("marks what is already known of the open chapter", async () => {
  const { state, getPovResults, show } = setup();

  await show();

  expect(getPovResults).toHaveBeenCalledWith("ch-1", ["He ran.", "She hid."]);
  expect(state.shown!("He ran.")).toEqual([headHop]);
  expect(state.shown!("She hid.")).toEqual([]);
  expect(state.shown!("Typed since.")).toBeUndefined();
});

it("asks nothing when no chapter is open", async () => {
  const { getPovResults, show } = setup(null);

  await show();

  expect(getPovResults).not.toHaveBeenCalled();
});

it("drops an answer for a chapter that is no longer open", async () => {
  const { state, getPovResults, show } = setup();
  const answer = await getPovResults();
  getPovResults.mockImplementation(async () => {
    state.chapterId = "ch-2";
    return answer;
  });

  await show();

  expect(state.shown).toBeNull();
});

it("reports a failure and leaves the marks alone", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  const { state, getPovResults, onMessage, show } = setup();
  getPovResults.mockRejectedValue(new Error("boom"));

  await show();

  expect(state.shown).toBeNull();
  expect(onMessage).toHaveBeenCalledWith("Point-of-view marks: boom");
});
