import type { ApiClient } from "../api/client";
import type { PovProblem } from "../api/types";
import { reportError } from "../log";
import { povProblemText } from "./povProblemText";
import type { ResponseObject } from "./responseArea";
import type { MarkedPovSentence } from "./wysiwyg";

export const SET_POV_IGNORED_FUNCTION = "set-pov-ignored";
export const SHOW_POV_EXAMPLES_FUNCTION = "show-pov-examples";

/** A paragraph whose problems the response area lists. */
interface ListedParagraph {
  text: string;
  problems: PovProblem[];
}

/** What the ignore buttons carry; *listed* is the list the button stands in, if any, to be drawn again. */
export interface PovIgnoreChoice {
  chapterId: string;
  sentence: string;
  ignored: boolean;
  listed?: ListedParagraph;
}

/** A right-clicked sentence, which the Examples button carries to have its menu drawn again. */
export interface PovMenuSubject {
  chapterId: string;
  marked: MarkedPovSentence;
}

export interface SetPovIgnoredDeps {
  api: Pick<ApiClient, "setPovSentenceIgnored">;
  onChanged: () => void;
  onList: (objects: ResponseObject[]) => void;
  onMessage: (text: string) => void;
}

/** The menu for a right-clicked sentence: what is said of it, with the examples once asked for, and the button to ignore it. */
export function povProblemMenu(subject: PovMenuSubject, withExamples = false): ResponseObject[] {
  const { chapterId, marked } = subject;
  const ignore: PovIgnoreChoice = { chapterId, sentence: marked.sentence, ignored: true };
  const offersExamples = !withExamples && marked.problems.some(({ examples }) => examples.length > 0);
  return [
    ...marked.problems.flatMap(({ message, examples }) => [
      ...message.split("\n").map((text) => ({ text })),
      ...(withExamples ? examples.map((example) => ({ text: `Example: ${example}` })) : []),
    ]),
    ...(offersExamples ? [{ button: { label: "Examples", function: SHOW_POV_EXAMPLES_FUNCTION, args: subject } }] : []),
    { button: { label: "Ignore in this sentence", function: SET_POV_IGNORED_FUNCTION, args: ignore } },
  ];
}

/** The lines of each problem of *listed*; the last line of each sentence has the button to ignore it or stop ignoring it. */
export function povProblemLines(chapterId: string, listed: ListedParagraph): ResponseObject[] {
  return listed.problems.flatMap((problem, index) => {
    const { start, end, ignored } = problem;
    const lines: ResponseObject[] = povProblemText(problem).map((text) => ({ text }));
    if (ignored) {
      lines[0].text = `Ignored: ${lines[0].text}`;
    }
    if (listed.problems[index + 1]?.start !== start) {
      const args: PovIgnoreChoice = { chapterId, sentence: listed.text.slice(start, end), ignored: !ignored, listed };
      const label = ignored ? "Stop ignoring" : "Ignore in this sentence";
      lines[lines.length - 1].button = { label, function: SET_POV_IGNORED_FUNCTION, args };
    }
    return lines;
  });
}

/** Store the writer's choice, then have the marks, and the list the choice was made in, drawn again. */
export async function setPovIgnored(
  { api, onChanged, onList, onMessage }: SetPovIgnoredDeps,
  { chapterId, sentence, ignored, listed }: PovIgnoreChoice,
): Promise<void> {
  try {
    await api.setPovSentenceIgnored(chapterId, sentence, ignored);
  } catch (error) {
    reportError("Ignore point of view", error, onMessage);
    return;
  }
  onChanged();
  if (listed !== undefined) {
    const problems = listed.problems.map((problem) =>
      listed.text.slice(problem.start, problem.end) === sentence ? { ...problem, ignored } : problem,
    );
    onList(povProblemLines(chapterId, { text: listed.text, problems }));
  }
}
