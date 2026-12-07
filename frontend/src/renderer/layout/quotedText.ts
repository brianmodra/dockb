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
