import type { PovProblem } from "../api/types";

/** What the response area says of *problem*, line by line: what is wrong, and then how to fix it when that is known. */
export function povProblemText({ problem, explanation, suggestion }: PovProblem): string[] {
  return [`${problem}: ${explanation}`, ...(suggestion ? [`Suggestion: ${suggestion}`] : [])];
}
