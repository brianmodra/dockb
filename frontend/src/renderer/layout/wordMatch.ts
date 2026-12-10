/**
 * The rule of the chapter list's Word filter and the editor's search, applied to text in the editor. It is the
 * rule `dockb.services.word_match` gives the server: each typed word starts a
 * word of the text and may run on into a longer word, the typed words follow
 * one another separated by any run of whitespace, and case is ignored. A
 * match here runs on to the end of its last word, so the highlight covers
 * whole words.
 */

const WORD_START = "(?<![\\p{L}\\p{N}])";
const REST_OF_WORD = "[\\p{L}\\p{N}]*";

// The pattern carries the `u` flag, which rejects an escape before any character that is not regex
// syntax, so "-" stays bare: outside a character class it is already literal.
function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
}

export interface WordRange {
  from: number;
  to: number;
}

/** The stretches of *text* the typed *words* match, in order; none when no word was typed. */
export function wordRanges(text: string, words: string): WordRange[] {
  const typed = words.split(/\s+/).filter(Boolean);
  if (typed.length === 0) {
    return [];
  }
  const pattern = new RegExp(WORD_START + typed.map(escapeRegExp).join(`${REST_OF_WORD}\\s+`) + REST_OF_WORD, "giu");
  return Array.from(text.matchAll(pattern), (match) => ({ from: match.index, to: match.index + match[0].length }));
}

export interface SearchSteps {
  previous: WordRange | null;
  next: WordRange | null;
}

/**
 * The matches before and after the caret. With no match on one side, that side
 * is the match the caret is in when it is scrolled out of sight, so either
 * button brings the writer back to it.
 */
export function searchSteps(matches: WordRange[], caret: number, isOnScreen: (match: WordRange) => boolean): SearchSteps {
  const current = matches.find(({ from, to }) => from <= caret && caret < to) ?? null;
  const returnTo = current !== null && !isOnScreen(current) ? current : null;
  return {
    previous: matches.filter(({ to }) => to <= caret).at(-1) ?? returnTo,
    next: matches.find(({ from }) => from > caret) ?? returnTo,
  };
}
