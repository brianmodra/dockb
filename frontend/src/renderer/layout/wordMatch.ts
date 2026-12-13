/**
 * The rule of the chapter list's Word filter and the editor's search, applied to text in the editor. It is the
 * rule `dockb.services.word_match` gives the server: typed words that begin with a letter or digit start a word
 * of the text, typed words that begin with punctuation may start inside one, each typed word may run on into a
 * longer word, the typed words follow one another separated by any run of whitespace, and case is ignored. A
 * typed apostrophe finds any of `'‘’`, a typed double quote any of `"“”`, and a typed ellipsis finds `...` or `…`, with spaces next to it counting for
 * nothing, typed or in the text. A match here runs on to the end of its last word, so the highlight covers whole words.
 */

const WORD_START = "(?<![\\p{L}\\p{N}])";
const WORD_END = "(?![\\p{L}\\p{N}])";
const REST_OF_WORD = "[\\p{L}\\p{N}]*";
const ANY_APOSTROPHE = "['‘’]";
const ANY_ELLIPSIS = "(?:…|\\.{3})";
const ANY_DOUBLE_QUOTE = '["“”]';
const TYPED_QUOTE = /['‘’"“”]/g;
const TYPED_ELLIPSIS = /\.{3}|…/;
const TYPED_SPACED_ELLIPSIS = /\s*(\.{3}|…)\s*/g;

// The pattern carries the `u` flag, which rejects an escape before any character that is not regex
// syntax, so "-" stays bare: outside a character class it is already literal.
function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
}

function literal(text: string): string {
  return escapeRegExp(text).replace(TYPED_QUOTE, (quote) => ('"“”'.includes(quote) ? ANY_DOUBLE_QUOTE : ANY_APOSTROPHE));
}

/**
 * The pattern for one typed *word*, whose ellipses have lost the spaces typed around them. An ellipsis may have
 * space on whichever side the word has more text, and ends the word before it, which may therefore run on.
 */
function typedWordPattern(word: string): string {
  const parts = word.split(TYPED_ELLIPSIS);
  let pattern = literal(parts[0]);
  for (let index = 1; index < parts.length; index += 1) {
    const spaceBefore = parts[index - 1] ? `${REST_OF_WORD}\\s*` : "";
    const spaceAfter = parts[index] ? "\\s*" : "";
    pattern += spaceBefore + ANY_ELLIPSIS + spaceAfter + literal(parts[index]);
  }
  return pattern;
}

export interface WordRange {
  from: number;
  to: number;
}

function typedWords(words: string): string[] {
  return words.replace(TYPED_SPACED_ELLIPSIS, "$1").split(/\s+/).filter(Boolean);
}

function startsWithWordCharacter(word: string): boolean {
  return /^[\p{L}\p{N}]/u.test(word);
}

function rangesOf(text: string, pattern: string): WordRange[] {
  return Array.from(text.matchAll(new RegExp(pattern, "giu")), (match) => ({ from: match.index, to: match.index + match[0].length }));
}

/** The stretches of *text* the typed *words* match, in order; none when no word was typed. */
export function wordRanges(text: string, words: string): WordRange[] {
  const typed = typedWords(words);
  if (typed.length === 0) {
    return [];
  }
  const wordStart = startsWithWordCharacter(typed[0]) ? WORD_START : "";
  return rangesOf(text, wordStart + typed.map(typedWordPattern).join(`${REST_OF_WORD}\\s+`) + REST_OF_WORD);
}

/** As {@link wordRanges}, except that the typed words match only whole words of the text: none runs on into a longer one. */
export function wholeWordRanges(text: string, words: string): WordRange[] {
  const typed = typedWords(words);
  if (typed.length === 0) {
    return [];
  }
  const wordStart = startsWithWordCharacter(typed[0]) ? WORD_START : "";
  const wordEnd = /[\p{L}\p{N}]$/u.test(typed[typed.length - 1]) ? WORD_END : "";
  return rangesOf(text, wordStart + typed.map(typedWordPattern).join("\\s+") + wordEnd);
}

/** *ranges* in text order, with any that overlap or touch joined into one. */
export function mergedRanges(ranges: WordRange[]): WordRange[] {
  const merged: WordRange[] = [];
  for (const range of [...ranges].sort((a, b) => a.from - b.from || a.to - b.to)) {
    const last = merged[merged.length - 1];
    if (last !== undefined && range.from <= last.to) {
      last.to = Math.max(last.to, range.to);
    } else {
      merged.push({ ...range });
    }
  }
  return merged;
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
