/** The same characters as `DOUBLE_QUOTE_CHARS` in the server's `services/dialogue.py`, which finds the quotes. */
const DOUBLE_QUOTES = '"“”„‟«»〝〞〟＂';
const ANY_DOUBLE_QUOTE = new RegExp(`[${DOUBLE_QUOTES}]`, "g");
const DOUBLE_QUOTED = new RegExp(`^\\s*[${DOUBLE_QUOTES}].*[^\\s${DOUBLE_QUOTES}].*[${DOUBLE_QUOTES}]\\s*$`, "s");

/** Whether *text* starts and ends with a double quote character, of any kind, and has words between them. */
export function isDoubleQuoted(text: string): boolean {
  return DOUBLE_QUOTED.test(text);
}

export function withoutWhitespace(text: string): string {
  return text.replace(/\s+/g, "");
}

/** *text* without whitespace or double quote characters, which is how the words of two quotes are compared. */
export function quotedWords(text: string): string {
  return withoutWhitespace(text).replace(ANY_DOUBLE_QUOTE, "");
}

/** How many times the quote *quoted*, with its quote characters, appears in *text*, whichever characters each uses. */
export function countQuoted(text: string, quoted: string): number {
  const sameQuotes = (value: string): string => withoutWhitespace(value).replace(ANY_DOUBLE_QUOTE, '"');
  return sameQuotes(text).split(sameQuotes(quoted)).length - 1;
}

export interface EnclosingQuote {
  text: string;
  precedingText: string;
}

const A_DOUBLE_QUOTE = new RegExp(`[${DOUBLE_QUOTES}]`);

/**
 * The quote that *selected* is, or lies inside, given the paragraph's text
 * before and after it, with the paragraph's text before that quote. A quote
 * opens at a double quote character with an even number of them before it, and
 * closes at the next one. A selection across a quote's edge has no quote.
 */
export function enclosingQuote(preceding: string, selected: string, following: string): EnclosingQuote | null {
  if (isDoubleQuoted(selected)) {
    return { text: selected, precedingText: preceding };
  }
  const quotesBefore = preceding.match(ANY_DOUBLE_QUOTE)?.length ?? 0;
  if (A_DOUBLE_QUOTE.test(selected) || quotesBefore % 2 === 0) {
    return null;
  }
  const close = following.search(A_DOUBLE_QUOTE);
  if (close === -1) {
    return null;
  }
  let open = preceding.length - 1;
  while (!A_DOUBLE_QUOTE.test(preceding[open])) {
    open -= 1;
  }
  return { text: preceding.slice(open) + selected + following.slice(0, close + 1), precedingText: preceding.slice(0, open) };
}
