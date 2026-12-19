import type { PovProblem } from "../api/types";

/** What the response area says of *problem*, line by line: what is wrong, and then each suggested rewrite. */
export function povProblemText({ problem, explanation, suggested }: PovProblem): string[] {
  return [`${problem}: ${explanation}`, ...(suggested ?? []).map((rewrite) => `Suggestion: ${rewrite}`)];
}
