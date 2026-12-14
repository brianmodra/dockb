/** Completing a prompt command while it is typed at the start of a line of the chat box. */

const MAX_COMPLETIONS = 5;

/** The command word being typed, from *start* to *end* of the chat text, and the names it could become. */
export interface CommandCompletion {
  start: number;
  end: number;
  names: string[];
}

/**
 * The commands the word at *caret* could complete to, when that word starts its
 * line with a slash: at most five, in the order of *names*, ignoring case. Null
 * when the caret is not in such a word, nothing matches, or the word is already
 * a whole command name, so that Enter runs it rather than completing it.
 */
export function commandCompletion(text: string, caret: number, names: readonly string[]): CommandCompletion | null {
  const start = text.lastIndexOf("\n", caret - 1) + 1;
  if (text[start] !== "/") {
    return null;
  }
  const wordEnd = text.slice(start).search(/\s/);
  const end = wordEnd === -1 ? text.length : start + wordEnd;
  if (caret > end) {
    return null;
  }
  const typed = text.slice(start, caret).toLowerCase();
  const word = text.slice(start, end).toLowerCase();
  if (names.some((name) => name.toLowerCase() === word)) {
    return null;
  }
  const matching = names.filter((name) => name.toLowerCase().startsWith(typed)).slice(0, MAX_COMPLETIONS);
  return matching.length === 0 ? null : { start, end, names: matching };
}

/** The chat text with *name* in place of the completed word, and the caret just after it. */
export function acceptCompletion(
  text: string,
  completion: CommandCompletion,
  name: string,
): { text: string; caret: number } {
  return {
    text: text.slice(0, completion.start) + name + text.slice(completion.end),
    caret: completion.start + name.length,
  };
}
