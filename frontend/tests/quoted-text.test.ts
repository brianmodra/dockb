import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { countQuoted, enclosingQuote, quotedWords, singleQuotes } from "../src/renderer/layout/quotedText";

interface QuotedParagraph {
  name: string;
  text: string;
  quotes: string[];
}

/** The server's tests read the same file, which keeps the two copies of the rules alike. */
const paragraphs = JSON.parse(
  readFileSync(resolve(__dirname, "../../tests/fixtures/single_quoted_dialogue.json"), "utf8"),
) as QuotedParagraph[];

describe("finding dialogue in single quotes", () => {
  it.each(paragraphs)("finds $name", ({ text, quotes }) => {
    expect(singleQuotes(text).map(({ open, close }) => text.slice(open + 1, close))).toEqual(quotes);
  });
});

describe("the single quote around a selection", () => {
  it("takes a selection that is a whole quote as it is", () => {
    for (const text of ["'Hi.'", "\u2018Don\u2019t.\u2019", " 'Hi.' "]) {
      expect(enclosingQuote("He said ", text, " and left.", "single")).toEqual({ text, precedingText: "He said " });
    }
  });

  it("widens words inside a quote to the whole quote, past apostrophes on both sides", () => {
    expect(enclosingQuote("Tom's dog. 'No,' she said. 'We don't ", "want the dogs'", " bowl.' She left.", "single")).toEqual({
      text: "'We don't want the dogs' bowl.'",
      precedingText: "Tom's dog. 'No,' she said. ",
    });
  });

  it("finds nothing outside a quote, across a quote's edge, or in a quote that never closes", () => {
    expect(enclosingQuote("'No,' she ", "said", " to Tom's dog.", "single")).toBeNull();
    expect(enclosingQuote("He said ", "'I will", " go.'", "single")).toBeNull();
    expect(enclosingQuote("He said 'I ", "will go,' he", " said.", "single")).toBeNull();
    expect(enclosingQuote("He said 'I ", "will", " go.", "single")).toBeNull();
    expect(enclosingQuote("The dogs' ", "bowl", " wasn't Tom's.", "single")).toBeNull();
  });

  it("leaves the other kind of quote alone", () => {
    expect(enclosingQuote('He said "I ', "will", ' go."', "single")).toBeNull();
    expect(enclosingQuote("He said 'I ", "will", " go.'", "double")).toBeNull();
  });
});

describe("comparing single quotes", () => {
  it("compares words whichever single marks each quote has", () => {
    expect(quotedWords("\u2018Don\u2019t go,\u2019", "single")).toBe(quotedWords("Don't go,", "single"));
  });

  it("tells quotes apart by their single marks when the document uses double quotes", () => {
    expect(quotedWords("\"We're here.\"", "double")).not.toBe(quotedWords("Were here.", "double"));
  });

  it("counts a quote by its marks, not its bare words", () => {
    expect(countQuoted("No. 'No.' he said. \u2018No.\u2019", "'No.'", "single")).toBe(2);
  });
});
