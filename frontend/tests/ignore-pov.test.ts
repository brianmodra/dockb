import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { PovProblem } from "../src/renderer/api/types";
import { povProblemLines, povProblemMenu, SHOW_POV_EXAMPLES_FUNCTION, SET_POV_IGNORED_FUNCTION, setPovIgnored } from "../src/renderer/layout/ignorePov";

const TEXT = "He ran. She hated him.";
const telling: PovProblem = { start: 0, end: 7, problem: "Telling", explanation: "It sums up.", ignored: false };
const headHop: PovProblem = { start: 8, end: 22, problem: "Head hop", explanation: "He cannot know.", ignored: true };
const filterWord: PovProblem = { ...headHop, problem: "Filter word", explanation: "It reports." };
const listed = { text: TEXT, problems: [telling, headHop, filterWord] };
const buttonFor = (label: string, sentence: string, ignored: boolean, list = listed) => ({
  button: { label, function: SET_POV_IGNORED_FUNCTION, args: { chapterId: "ch-1", sentence, ignored, listed: list } },
});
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

it("lists each problem, with one button for each sentence to ignore it or stop ignoring it", () => {
  expect(povProblemLines("ch-1", listed)).toEqual([
    { text: "Telling: It sums up.", ...buttonFor("Ignore in this sentence", "He ran.", true) },
    { text: "Ignored: Head hop: He cannot know." },
    { text: "Ignored: Filter word: It reports.", ...buttonFor("Stop ignoring", "She hated him.", false) },
  ]);
});

it("lists how to fix a problem under it, and the button under that", () => {
  const advised = { text: TEXT, problems: [{ ...telling, suggestion: 'something like "he fled"' }] };

  expect(povProblemLines("ch-1", advised)).toEqual([
    { text: "Telling: It sums up." },
    { text: 'Suggestion: something like "he fled"', ...buttonFor("Ignore in this sentence", "He ran.", true, advised) },
  ]);
});

it("offers examples in the menu of a marked sentence, and lists them under their problem once asked for", () => {
  const marked = {
    sentence: "He ran.",
    problems: [
      { message: "Telling: It sums up.\nSuggestion: shorter", examples: ["He fled.", "Off he went."] },
      { message: "Head hop: No.", examples: [] },
    ],
  };
  const ignore = {
    button: {
      label: "Ignore in this sentence",
      function: SET_POV_IGNORED_FUNCTION,
      args: { chapterId: "ch-1", sentence: "He ran.", ignored: true },
    },
  };

  expect(povProblemMenu({ chapterId: "ch-1", marked })).toEqual([
    { text: "Telling: It sums up." },
    { text: "Suggestion: shorter" },
    { text: "Head hop: No." },
    { button: { label: "Examples", function: SHOW_POV_EXAMPLES_FUNCTION, args: { chapterId: "ch-1", marked } } },
    ignore,
  ]);
  expect(povProblemMenu({ chapterId: "ch-1", marked }, true)).toEqual([
    { text: "Telling: It sums up." },
    { text: "Suggestion: shorter" },
    { text: "Example: He fled." },
    { text: "Example: Off he went." },
    { text: "Head hop: No." },
    ignore,
  ]);
});

it("offers no examples when there are none", () => {
  const marked = { sentence: "He ran.", problems: [{ message: "Head hop: No.", examples: [] }] };

  expect(povProblemMenu({ chapterId: "ch-1", marked }).map((object) => object.button?.label)).toEqual([
    undefined,
    "Ignore in this sentence",
  ]);
});

it("stores a choice made in the menu without listing anything", async () => {
  const given = deps();

  await setPovIgnored(given, { chapterId: "ch-1", sentence: "He ran.", ignored: true });

  expect(given.onChanged).toHaveBeenCalledTimes(1);
  expect(given.onList).not.toHaveBeenCalled();
});

it("stores the choice and then has the marks drawn again", async () => {
  const given = deps();

  await setPovIgnored(given, { chapterId: "ch-1", sentence: "He ran.", ignored: true, listed });

  expect(given.api.setPovSentenceIgnored).toHaveBeenCalledWith("ch-1", "He ran.", true);
  expect(given.onChanged).toHaveBeenCalledTimes(1);
});

it("lists the paragraph again once its sentence is no longer ignored", async () => {
  const given = deps();

  await setPovIgnored(given, stop);

  const relisted = { text: TEXT, problems: listed.problems.map((problem) => ({ ...problem, ignored: false })) };
  expect(given.onList).toHaveBeenCalledWith([
    { text: "Telling: It sums up.", ...buttonFor("Ignore in this sentence", "He ran.", true, relisted) },
    { text: "Head hop: He cannot know." },
    { text: "Filter word: It reports.", ...buttonFor("Ignore in this sentence", "She hated him.", true, relisted) },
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
