import type { ApiClient } from "../api/client";
import type { PovProblem } from "../api/types";
import { reportError } from "../log";
import type { ResponseObject } from "./responseArea";
import type { MarkedPovSentence } from "./wysiwyg";

export const SET_POV_IGNORED_FUNCTION = "set-pov-ignored";
export const REPLACE_SENTENCE_FUNCTION = "replace-sentence";

/** A paragraph whose problems the response area lists. */
interface ListedParagraph {
  text: string;
  problems: PovProblem[];
}

/** What the ignore buttons carry; *listed* is the list the button stands in, to be drawn again. */
export interface PovIgnoreChoice {
  chapterId: string;
  sentence: string;
  ignored: boolean;
  listed?: ListedParagraph;
}

/** What a suggestion's button carries: the text it replaces, and where that started when the menu opened. */
export interface SentenceReplacement {
  from: number;
  text: string;
  rewrite: string;
}

export interface SetPovIgnoredDeps {
  api: Pick<ApiClient, "setPovSentenceIgnored">;
  onChanged: () => void;
  onList: (objects: ResponseObject[]) => void;
  onMessage: (text: string) => void;
}

/** The menu for a right-clicked sentence: each problem with the rewrites to choose from, and the button to ignore them. */
export function povProblemMenu(chapterId: string, { sentence, problems }: MarkedPovSentence): ResponseObject[] {
  const args: PovIgnoreChoice = { chapterId, sentence, ignored: true };
  return [
    ...problems.flatMap(({ from, text, message, suggested }) => [
      { text: message },
      ...(suggested.length > 0 ? [{ text: "Replace the sentence with:" }] : []),
      ...suggested.map((rewrite) => {
        const replacement: SentenceReplacement = { from, text, rewrite };
        return { button: { label: rewrite, function: REPLACE_SENTENCE_FUNCTION, args: replacement } };
      }),
    ]),
    { button: { label: "Ignore in this sentence", function: SET_POV_IGNORED_FUNCTION, args } },
  ];
}

/** A line for each problem of *listed*; the last one of an ignored sentence has the button to stop ignoring it. */
export function povProblemLines(chapterId: string, listed: ListedParagraph): ResponseObject[] {
  return listed.problems.map(({ start, end, problem, explanation, ignored }, index) => {
    const text = `${problem}: ${explanation}`;
    if (!ignored) {
      return { text };
    }
    const line = { text: `Ignored: ${text}` };
    if (listed.problems[index + 1]?.start === start) {
      return line;
    }
    const args: PovIgnoreChoice = { chapterId, sentence: listed.text.slice(start, end), ignored: false, listed };
    return { ...line, button: { label: "Stop ignoring", function: SET_POV_IGNORED_FUNCTION, args } };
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
