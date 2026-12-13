import type { ChapterListRow } from "../api/types";
import { mergedRanges, wholeWordRanges, type WordRange } from "./wordMatch";

/**
 * A search for the characters a typed word names: the text the server marked as naming them, and every whole
 * word of their names, which also finds a name typed since the chapter's last mention pass.
 */
export interface CharacterQuery {
  /** The character chapters' titles, as the chapter's `<span character="Title">` carries them. */
  titles: string[];
  /** Each title, first name, surname and nickname of those characters. */
  names: string[];
}

/** What the editor's search looks for: typed words, or the characters one typed word names. */
export type SearchQuery = string | CharacterQuery;

function distinct(names: string[]): string[] {
  const seen = new Set<string>();
  return names.filter((name) => {
    const key = name.toLocaleLowerCase();
    if (name === "" || seen.has(key)) {
      return false;
    }
    seen.add(key);
    return true;
  });
}

function namesOf(row: ChapterListRow): string[] {
  return distinct([row.title, row.first_name ?? "", row.surname ?? "", ...(row.nicknames ?? [])].map((name) => name.trim()));
}

/** The characters among *rows* that the single word *typed* names, ignoring case; null for anything else. */
export function characterQueryFor(typed: string, rows: ChapterListRow[]): CharacterQuery | null {
  const word = typed.trim();
  if (word === "" || /\s/.test(word)) {
    return null;
  }
  const key = word.toLocaleLowerCase();
  const named = rows.filter(
    (row) => row.category === "Character" && namesOf(row).some((name) => name.toLocaleLowerCase() === key),
  );
  if (named.length === 0) {
    return null;
  }
  return { titles: named.map((row) => row.title), names: distinct(named.flatMap(namesOf)) };
}

/** Every whole-word occurrence in *text* of the query's names, joined where they overlap. */
export function characterTextRanges(text: string, query: CharacterQuery): WordRange[] {
  return mergedRanges(query.names.flatMap((name) => wholeWordRanges(text, name)));
}

const TAG = /<\/?span\b[^>]*>/g;
const ANY_TAG = /<[^>]*>/g;
const CHARACTER_ATTRIBUTE = /(?:^|\s)character="([^"]*)"/;

function unescapeAttribute(value: string): string {
  return value
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&amp;/g, "&");
}

/** The insides of the `<span character="Title">` elements in *markdown* whose title is one of *titles*. */
function characterSpanRanges(markdown: string, titles: string[]): WordRange[] {
  const ranges: WordRange[] = [];
  const open: Array<{ from: number; counted: boolean }> = [];
  for (const tag of markdown.matchAll(TAG)) {
    if (tag[0].startsWith("</")) {
      const span = open.pop();
      if (span?.counted) {
        ranges.push({ from: span.from, to: tag.index });
      }
    } else {
      const title = CHARACTER_ATTRIBUTE.exec(tag[0])?.[1];
      open.push({ from: tag.index + tag[0].length, counted: title !== undefined && titles.includes(unescapeAttribute(title)) });
    }
  }
  return ranges;
}

/** The query's matches in the raw view's *markdown*: its character spans and names, never text inside a tag. */
export function rawCharacterRanges(markdown: string, query: CharacterQuery): WordRange[] {
  const tags = Array.from(markdown.matchAll(ANY_TAG), (tag) => ({ from: tag.index, to: tag.index + tag[0].length }));
  const outsideTags = characterTextRanges(markdown, query).filter(
    (range) => !tags.some((tag) => range.from < tag.to && tag.from < range.to),
  );
  return mergedRanges([...characterSpanRanges(markdown, query.titles), ...outsideTags]);
}

/** The runs of consecutive characters whose name mark carries one of *titles*, given each character's mark title. */
export function characterMarkRanges(markTitles: Array<string | null>, titles: string[]): WordRange[] {
  const ranges: WordRange[] = [];
  markTitles.forEach((title, index) => {
    if (title === null || !titles.includes(title)) {
      return;
    }
    const last = ranges[ranges.length - 1];
    if (last !== undefined && last.to === index) {
      last.to = index + 1;
    } else {
      ranges.push({ from: index, to: index + 1 });
    }
  });
  return ranges;
}
