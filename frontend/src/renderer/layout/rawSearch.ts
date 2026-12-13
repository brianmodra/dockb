import { StateEffect, StateField, type EditorState } from "@codemirror/state";
import { Decoration, EditorView, type DecorationSet } from "@codemirror/view";
import { rawCharacterRanges, type SearchQuery } from "./characterSearch";
import { wordRanges, type WordRange } from "./wordMatch";

/** Set what the raw view's search marks; null clears it. */
export const setRawSearchWords = StateEffect.define<SearchQuery | null>();

interface RawSearch {
  words: SearchQuery | null;
  matches: WordRange[];
  decorations: DecorationSet;
}

const mark = Decoration.mark({ class: "search-words" });

function rangesFor(text: string, words: SearchQuery | null): WordRange[] {
  if (words === null) {
    return [];
  }
  return typeof words === "string" ? wordRanges(text, words) : rawCharacterRanges(text, words);
}

function searchIn(text: string, words: SearchQuery | null): RawSearch {
  const matches = rangesFor(text, words);
  return { words, matches, decorations: Decoration.set(matches.map(({ from, to }) => mark.range(from, to))) };
}

/** The raw view's search marks, recomputed as its text changes. */
export const rawSearchField = StateField.define<RawSearch>({
  create: () => searchIn("", null),
  update: (search, transaction) => {
    let words = search.words;
    for (const effect of transaction.effects) {
      if (effect.is(setRawSearchWords)) {
        words = effect.value;
      }
    }
    const unchanged = words === search.words && (!transaction.docChanged || words === null);
    return unchanged ? search : searchIn(transaction.state.doc.toString(), words);
  },
  provide: (field) => EditorView.decorations.from(field, (search) => search.decorations),
});

export function rawSearchMatches(state: EditorState): WordRange[] {
  return state.field(rawSearchField).matches;
}
