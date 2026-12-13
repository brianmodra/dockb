import { describe, expect, it } from "vitest";
import type { ChapterListRow } from "../src/renderer/api/types";
import { characterQueryFor, characterTextRanges, rawCharacterRanges } from "../src/renderer/layout/characterSearch";
import { wholeWordRanges } from "../src/renderer/layout/wordMatch";

function character(title: string, first_name: string, surname: string, nicknames: string[] = []): ChapterListRow {
  return { id: `k-${title}`, title, act: "", index: 0, category: "Character", first_name, surname, nicknames };
}

const JAEL = character("Jael Karakas", "Jael", "Karakas", ["Jay"]);
const MIRA = character("Mira Stone", "Mira", "Stone");
const OTTO = character("Otto Stone", "Otto", "Stone");
const CHAPTER_ROW: ChapterListRow = { id: "c1", title: "Jay", act: "", index: 0, category: "Chapter" };

function texts(text: string, ranges: { from: number; to: number }[]): string[] {
  return ranges.map(({ from, to }) => text.slice(from, to));
}

describe("characterQueryFor", () => {
  it.each(["jay", "JAEL", "Karakas"])("recognises %s as a name of the character", (typed) => {
    const query = characterQueryFor(typed, [CHAPTER_ROW, JAEL, MIRA]);

    expect(query?.titles).toEqual(["Jael Karakas"]);
    expect(query?.names).toEqual(expect.arrayContaining(["Jael Karakas", "Jael", "Karakas", "Jay"]));
  });

  it("recognises a one-word title", () => {
    expect(characterQueryFor("bosun", [character("Bosun", "", "")])?.titles).toEqual(["Bosun"]);
  });

  it("finds every character a shared name belongs to", () => {
    expect(characterQueryFor("stone", [JAEL, MIRA, OTTO])?.titles).toEqual(["Mira Stone", "Otto Stone"]);
  });

  it.each(["", "  ", "Jael Karakas", "Ja", "Jaeltown"])("leaves %j to the ordinary search", (typed) => {
    expect(characterQueryFor(typed, [JAEL, MIRA])).toBeNull();
  });

  it("does not take a manuscript chapter's title for a character", () => {
    expect(characterQueryFor("jay", [CHAPTER_ROW])).toBeNull();
  });

  it("allows space around the typed word", () => {
    expect(characterQueryFor("  Jay ", [JAEL])?.titles).toEqual(["Jael Karakas"]);
  });
});

describe("wholeWordRanges", () => {
  it("matches the typed words whole, ignoring case, and not inside a longer word", () => {
    const text = "Jael met Jaeltown's jael and MacJael, then Jael’s friend.";
    expect(texts(text, wholeWordRanges(text, "Jael"))).toEqual(["Jael", "jael", "Jael"]);
  });

  it("matches several words in a row across any whitespace", () => {
    const text = "Jael  Karakas and Jael Karakasson";
    expect(texts(text, wholeWordRanges(text, "jael karakas"))).toEqual(["Jael  Karakas"]);
  });
});

describe("characterTextRanges", () => {
  it("finds each of the character's names as whole words, in order and without overlap", () => {
    const text = "Jay saw Jael Karakas, and Karakas saw Jaybird.";
    const query = characterQueryFor("jay", [JAEL])!;

    expect(texts(text, characterTextRanges(text, query))).toEqual(["Jay", "Jael Karakas", "Karakas"]);
  });
});

describe("rawCharacterRanges", () => {
  it("finds the character's spans and names, but nothing inside the markup", () => {
    const markdown = [
      '<span data-par-id="p1" data-mentions="Jael Karakas">',
      'He saw <span character="Jael Karakas">the <span style="font-style: italic">old</span> captain</span> and Jael.',
      '<span character="Mira Stone">Mira</span> waved.',
      "</span>",
    ].join("\n");
    const query = characterQueryFor("jael", [JAEL, MIRA])!;

    expect(texts(markdown, rawCharacterRanges(markdown, query))).toEqual([
      'the <span style="font-style: italic">old</span> captain',
      "Jael",
    ]);
  });
});
