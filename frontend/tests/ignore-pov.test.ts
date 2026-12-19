import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { PovProblem } from "../src/renderer/api/types";
import { povProblemLines, povProblemMenu, REPLACE_SENTENCE_FUNCTION, SET_POV_IGNORED_FUNCTION, setPovIgnored } from "../src/renderer/layout/ignorePov";

const TEXT = "He ran. She hated him.";
const telling: PovProblem = { start: 0, end: 7, problem: "Telling", explanation: "It sums up.", ignored: false };
const headHop: PovProblem = { start: 8, end: 22, problem: "Head hop", explanation: "He cannot know.", ignored: true };
const filterWord: PovProblem = { ...headHop, problem: "Filter word", explanation: "It reports." };
const listed = { text: TEXT, problems: [telling, headHop, filterWord] };
const stop = { chapterId: "ch-1", sentence: "She hated him.", ignored: false, listed };

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  vi.restoreAllMocks();
});

function deps() {
  return {
    api: { setPovSentenceIgnored: vi.fn(async () => ({ ignored: true })) },
    onChanged: vi.fn(),
    onList: vi.fn(),
    onMessage: vi.fn(),
  };
}

it("offers each problem's rewrites under it, and then to ignore the sentence", () => {
  const problems = [
    { from: 4, text: "He ran.", message: "Telling: It sums up.", suggested: ["He fled.", "He left."] },
    { from: 4, text: "He ran.", message: "Head hop: No.", suggested: [] },
  ];
  const replaceWith = (rewrite: string) => ({
    button: { label: rewrite, function: REPLACE_SENTENCE_FUNCTION, args: { from: 4, text: "He ran.", rewrite } },
  });

  expect(povProblemMenu("ch-1", { sentence: "He ran.", problems })).toEqual([
    { text: "Telling: It sums up." },
    { text: "Replace the sentence with:" },
    replaceWith("He fled."),
    replaceWith("He left."),
    { text: "Head hop: No." },
    {
      button: {
        label: "Ignore in this sentence",
        function: SET_POV_IGNORED_FUNCTION,
        args: { chapterId: "ch-1", sentence: "He ran.", ignored: true },
      },
    },
  ]);
});

it("lists an ignored sentence's problems as ignored, with one button to stop", () => {
  expect(povProblemLines("ch-1", listed)).toEqual([
    { text: "Telling: It sums up." },
    { text: "Ignored: Head hop: He cannot know." },
    { text: "Ignored: Filter word: It reports.", button: { label: "Stop ignoring", function: SET_POV_IGNORED_FUNCTION, args: stop } },
  ]);
});

it("leaves the suggestions out of the list", () => {
  expect(povProblemLines("ch-1", { text: TEXT, problems: [{ ...telling, suggested: ["He fled."] }] })).toEqual([
    { text: "Telling: It sums up." },
  ]);
});

it("stores the choice and then has the marks drawn again", async () => {
  const given = deps();

  await setPovIgnored(given, { chapterId: "ch-1", sentence: "He ran.", ignored: true });

  expect(given.api.setPovSentenceIgnored).toHaveBeenCalledWith("ch-1", "He ran.", true);
  expect(given.onChanged).toHaveBeenCalledTimes(1);
  expect(given.onList).not.toHaveBeenCalled();
});

it("lists the paragraph again once its sentence is no longer ignored", async () => {
  const given = deps();

  await setPovIgnored(given, stop);

  expect(given.onList).toHaveBeenCalledWith([
    { text: "Telling: It sums up." },
    { text: "Head hop: He cannot know." },
    { text: "Filter word: It reports." },
  ]);
});

it("changes nothing on screen when the choice cannot be stored", async () => {
  const given = deps();
  given.api.setPovSentenceIgnored.mockRejectedValue(new Error("boom"));

  await setPovIgnored(given, stop);

  expect(given.onMessage).toHaveBeenCalledWith("Ignore point of view: boom");
  expect(given.onChanged).not.toHaveBeenCalled();
  expect(given.onList).not.toHaveBeenCalled();
});
