import type { DialogueQuotes } from "../api/types";

/** The same characters as `DOUBLE_QUOTE_CHARS` in the server's `services/dialogue.py`, which finds the quotes. */
const DOUBLE_QUOTES = '"“”„‟«»〝〞〟＂';
const SINGLE_QUOTES = "'‘’";

const ANY_QUOTE: Record<DialogueQuotes, RegExp> = {
  double: new RegExp(`[${DOUBLE_QUOTES}]`, "g"),
  single: new RegExp(`[${SINGLE_QUOTES}]`, "g"),
};

/** Where a quote's opening and closing marks are in its text. */
export interface QuoteMarks {
  open: number;
  close: number;
}

type SingleQuoteRole = "opening" | "closing" | "apostrophe";

const BEFORE_A_WORD = /[\s\-–—([{"“”„‟«»'‘’]/;
const CLOSING_PUNCTUATION = /[.,;:!?)\]}]/;
const SHORT_FORM = /^(?:tis|twas|twere|twould|em|til|n|\d\ds?)(?![\p{L}\p{N}])/iu;
const LETTER_OR_DIGIT = /[\p{L}\p{N}]/u;

function singleQuoteRole(text: string, index: number): SingleQuoteRole | null {
  const before = text[index - 1] ?? " ";
  const after = text[index + 1] ?? " ";
  if (LETTER_OR_DIGIT.test(before) && LETTER_OR_DIGIT.test(after)) {
    return "apostrophe";
  }
  if (BEFORE_A_WORD.test(before) && !/\s/.test(after)) {
    if ((text[index] === "’" && LETTER_OR_DIGIT.test(after)) || SHORT_FORM.test(text.slice(index + 1))) {
      return "apostrophe";
    }
    if (!CLOSING_PUNCTUATION.test(after) || text.startsWith("...", index + 1)) {
      return "opening";
    }
  }
  return !/\s/.test(before) && !LETTER_OR_DIGIT.test(after) ? "closing" : null;
}

/** The mark that closes the quote opened before *marks*: the first after punctuation, or else a possible possessive. */
function closingSingleQuote(text: string, marks: Array<{ index: number; role: SingleQuoteRole | null }>): number | null {
  let possiblePossessive: number | null = null;
  for (const { index, role } of marks) {
    if (role === "closing") {
      if (!LETTER_OR_DIGIT.test(text[index - 1])) {
        return index;
      }
      possiblePossessive ??= index;
    } else if (role === "opening" && possiblePossessive !== null) {
      return possiblePossessive;
    }
  }
  return possiblePossessive;
}

/**
 * The quotes in *text*, one paragraph of a document whose dialogue is in single quotes.
 *
 * The rules are the server's, in `services/README_dialogue_quotes.md`.
 */
export function singleQuotes(text: string): QuoteMarks[] {
  const marks = Array.from(text.matchAll(ANY_QUOTE.single), ({ index }) => ({ index, role: singleQuoteRole(text, index) }));
  const quotes: QuoteMarks[] = [];
  let end = -1;
  marks.forEach(({ index: open, role }, position) => {
    if (role !== "opening" || open <= end) {
      return;
    }
    const close = closingSingleQuote(text, marks.slice(position + 1));
    if (close !== null) {
      quotes.push({ open, close });
      end = close;
    }
  });
  return quotes;
}

/** The quotes in *text*, one paragraph of a document whose dialogue is in double quotes: each two marks are a pair. */
function doubleQuotes(text: string): QuoteMarks[] {
  const marks = Array.from(text.matchAll(ANY_QUOTE.double), ({ index }) => index);
  return marks.flatMap((open, position) => (position % 2 === 0 && position + 1 < marks.length ? [{ open, close: marks[position + 1] }] : []));
}

const DOUBLE_QUOTED = new RegExp(`^\\s*[${DOUBLE_QUOTES}].*[^\\s${DOUBLE_QUOTES}].*[${DOUBLE_QUOTES}]\\s*$`, "s");

/** Whether *selected* starts and ends with the marks of a quote, and has words between them. */
function isWholeQuote(selected: string, quotesUsed: DialogueQuotes): boolean {
  if (quotesUsed === "double") {
    return DOUBLE_QUOTED.test(selected);
  }
  const start = selected.length - selected.trimStart().length;
  const last = selected.trimEnd().length - 1;
  return LETTER_OR_DIGIT.test(selected) && isMark(selected, start, "opening") && isMark(selected, last, "closing");
}

function isMark(text: string, index: number, role: SingleQuoteRole): boolean {
  return SINGLE_QUOTES.includes(text[index]) && singleQuoteRole(text, index) === role;
}

export function withoutWhitespace(text: string): string {
  return text.replace(/\s+/g, "");
}

/** *text* without whitespace or marks of the kind *quotesUsed*, which is how the words of two quotes are compared. */
export function quotedWords(text: string, quotesUsed: DialogueQuotes): string {
  return withoutWhitespace(text).replace(ANY_QUOTE[quotesUsed], "");
}

/** How many times the quote *quoted*, with its quote characters, appears in *text*, whichever characters each uses. */
export function countQuoted(text: string, quoted: string, quotesUsed: DialogueQuotes): number {
  const sameQuotes = (value: string): string => withoutWhitespace(value).replace(ANY_QUOTE[quotesUsed], '"');
  return sameQuotes(text).split(sameQuotes(quoted)).length - 1;
}

export interface EnclosingQuote {
  text: string;
  precedingText: string;
}

/**
 * The quote of the kind *quotesUsed* that *selected* is, or lies inside, given
 * the paragraph's text before and after it, with the paragraph's text before
 * that quote. A selection across a quote's edge has no quote.
 */
export function enclosingQuote(preceding: string, selected: string, following: string, quotesUsed: DialogueQuotes): EnclosingQuote | null {
  if (isWholeQuote(selected, quotesUsed)) {
    return { text: selected, precedingText: preceding };
  }
  const text = preceding + selected + following;
  const start = preceding.length;
  const end = start + selected.length;
  const quotes = quotesUsed === "single" ? singleQuotes(text) : doubleQuotes(text);
  const quote = quotes.find(({ open, close }) => open < start && end <= close);
  return quote === undefined ? null : { text: text.slice(quote.open, quote.close + 1), precedingText: text.slice(0, quote.open) };
}
