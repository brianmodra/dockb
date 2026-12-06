/**
 * The chapter list's Word filter, applied to text in the editor. It is the
 * rule `dockb.services.word_match` gives the server: each typed word starts a
 * word of the text and may run on into a longer word, the typed words follow
 * one another separated by any run of whitespace, and case is ignored. A
 * match here runs on to the end of its last word, so the highlight covers
 * whole words.
 */

const WORD_START = "(?<![\\p{L}\\p{N}])";
const REST_OF_WORD = "[\\p{L}\\p{N}]*";

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\/-]/g, "\\$&");
}

/** The stretches of *text* the typed *words* match, in order; none when no word was typed. */
export function wordRanges(text: string, words: string): Array<{ from: number; to: number }> {
  const typed = words.split(/\s+/).filter(Boolean);
  if (typed.length === 0) {
    return [];
  }
  const pattern = new RegExp(WORD_START + typed.map(escapeRegExp).join(`${REST_OF_WORD}\\s+`) + REST_OF_WORD, "giu");
  return Array.from(text.matchAll(pattern), (match) => ({ from: match.index, to: match.index + match[0].length }));
}
