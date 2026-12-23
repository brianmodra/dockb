import { afterEach, describe, expect, it, vi } from "vitest";
import { FormatPopup, popupPlacement, selectionPopupRows } from "../src/renderer/layout/formatPopup";
import { enclosingQuote } from "../src/renderer/layout/quotedText";
import type { ResponseButton } from "../src/renderer/layout/responseArea";
import type { SelectionContext } from "../src/renderer/layout/wysiwyg";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

function sampleContext(overrides: Partial<SelectionContext> = {}): SelectionContext {
  return {
    text: "Rain fell on the plain.",
    precedingText: "",
    followingText: "",
    paragraphIds: ["p1"],
    paragraphIndexes: [0],
    layout: { kind: "normal", variant: "" },
    format: { style: "", weight: "", family: "", size: "", decoration: "" },
    wholeParagraph: false,
    start: { paragraphId: "p1", paragraphIndex: 0, sentenceIndex: 0, offset: 0 },
    end: { paragraphId: "p1", paragraphIndex: 0, sentenceIndex: 0, offset: 23 },
    ...overrides,
  };
}

const labels = (rows: ResponseButton[][]): string[][] => rows.map((row) => row.map((button) => button.label));

describe("the formatting popup's rows", () => {
  it("offers the font row, the size row and Clear formatting for part of a paragraph", () => {
    expect(labels(selectionPopupRows(sampleContext(), "double"))).toEqual([
      ["Italic (^I)", "Bold (^B)", "Underline (^U)", "Monospace", "Normal font"],
      ["Large", "Small", "Normal size"],
      ["Clear formatting"],
    ]);
  });

  it("gives each font and size button its format args", () => {
    const rows = selectionPopupRows(sampleContext(), "double");
    const buttons = [...rows[0], ...rows[1], ...rows[2]];

    expect(buttons.every((button) => button.function === "format")).toBe(true);
    expect(buttons.map((button) => button.args)).toEqual([
      { toggle: "italic" },
      { toggle: "bold" },
      { toggle: "underline" },
      { changes: { family: "monospace" } },
      { changes: { style: "", weight: "", family: "", decoration: "" } },
      { changes: { size: "1.5em" } },
      { changes: { size: "0.75em" } },
      { changes: { size: "1em" } },
      { changes: { style: "", weight: "", family: "", decoration: "", size: "1em" } },
    ]);
  });

  it("adds a quote row before Clear formatting when the whole paragraph is selected", () => {
    const rows = selectionPopupRows(sampleContext({ wholeParagraph: true }), "double");

    expect(labels(rows)[2]).toEqual(["Quote paragraph (as being read)", "Quote paragraph (as being written)"]);
    expect(labels(rows)[3]).toEqual(["Clear formatting"]);
    expect(rows[2][0]).toEqual({
      label: "Quote paragraph (as being read)",
      function: "quote",
      args: {
        layout: { kind: "quoted", variant: "reading" },
        paragraph_ids: ["p1"],
        paragraph_indexes: [0],
        start: { paragraph_id: "p1", paragraph_index: 0, sentence_index: 0, offset: 0 },
        end: { paragraph_id: "p1", paragraph_index: 0, sentence_index: 0, offset: 23 },
        text: "Rain fell on the plain.",
      },
    });
  });

  it("offers only the quote layout that would change an already quoted paragraph", () => {
    const reading = selectionPopupRows(sampleContext({ wholeParagraph: true, layout: { kind: "quoted", variant: "reading" } }), "double");
    const writing = selectionPopupRows(sampleContext({ wholeParagraph: true, layout: { kind: "quoted", variant: "writing" } }), "double");

    expect(labels(reading)[2]).toEqual(["Quote paragraph (as being written)"]);
    expect(labels(writing)[2]).toEqual(["Quote paragraph (as being read)"]);
  });

  it("ends with Dialogue, for the whole quote, when words inside a quote are selected", () => {
    const rows = selectionPopupRows(
      sampleContext({ text: "will", precedingText: 'He said "I ', followingText: ' go," and left.' }),
      "double",
    );

    expect(labels(rows).at(-1)).toEqual(["Dialogue"]);
    expect(labels(rows).at(-2)).toEqual(["Clear formatting"]);
    expect(rows.at(-1)![0]).toEqual({
      label: "Dialogue",
      function: "dialog-attribution",
      args: { paragraph_id: "p1", text: '"I will go,"', preceding_text: "He said " },
    });
  });

  it("offers Dialogue for the kind of quote the document uses", () => {
    const inSingleQuotes = sampleContext({ text: "will", precedingText: "He said 'I ", followingText: " go,' and left." });

    expect(selectionPopupRows(inSingleQuotes, "single").at(-1)![0].args).toEqual({
      paragraph_id: "p1",
      text: "'I will go,'",
      preceding_text: "He said ",
    });
    expect(labels(selectionPopupRows(inSingleQuotes, "double")).flat()).not.toContain("Dialogue");
  });

  it("offers no Dialogue for words outside any quote", () => {
    const rows = selectionPopupRows(
      sampleContext({ text: "left", precedingText: 'He said "I will go," and ', followingText: "." }),
      "double",
    );

    expect(labels(rows).flat()).not.toContain("Dialogue");
  });
});

describe("finding the quote around a selection", () => {
  it("takes a selection that is a whole quote, of any double quote character, as it is", () => {
    for (const text of ['"Hi."', "\u201cHi.\u201d", "\u00abHi.\u00bb"]) {
      expect(enclosingQuote("He said ", text, " and left.", "double")).toEqual({ text, precedingText: "He said " });
    }
  });

  it("widens words inside a quote to the whole quote", () => {
    expect(enclosingQuote("\u201cNo,\u201d she said. \u201cWe ", "should", " wait.\u201d", "double")).toEqual({
      text: "\u201cWe should wait.\u201d",
      precedingText: "\u201cNo,\u201d she said. ",
    });
  });

  it("finds nothing outside a quote, across a quote's edge, or in a quote that never closes", () => {
    expect(enclosingQuote('"No," she ', "said", ".", "double")).toBeNull();
    expect(enclosingQuote("He said ", '"I will', ' go."', "double")).toBeNull();
    expect(enclosingQuote('He said "I ', "will", " go.", "double")).toBeNull();
    expect(enclosingQuote("", "Hi.", "", "double")).toBeNull();
  });
});

describe("where the formatting popup sits", () => {
  const size = { width: 300, height: 80 };
  const viewport = { width: 1000, height: 700 };

  it("sits above the selection's first line, at its left", () => {
    expect(popupPlacement(size, { left: 200, top: 300, bottom: 318 }, { left: 50, top: 340, bottom: 358 }, viewport)).toEqual({
      left: 200,
      top: 300 - 80 - 4,
      below: false,
    });
  });

  it("sits under the last line when there is no room above the first", () => {
    expect(popupPlacement(size, { left: 200, top: 60, bottom: 78 }, { left: 50, top: 100, bottom: 118 }, viewport)).toEqual({
      left: 50,
      top: 118 + 4,
      below: true,
    });
  });

  it("stays inside the window at every edge", () => {
    expect(popupPlacement(size, { left: 900, top: 300, bottom: 318 }, { left: 900, top: 300, bottom: 318 }, viewport).left).toBe(700);
    expect(popupPlacement(size, { left: -20, top: 300, bottom: 318 }, { left: -20, top: 300, bottom: 318 }, viewport).left).toBe(0);
    expect(popupPlacement(size, { left: 10, top: 40, bottom: 58 }, { left: 10, top: 660, bottom: 690 }, viewport).top).toBe(620);
  });
});

describe("the formatting popup", () => {
  const edge = { left: 100, top: 300, bottom: 318 };
  const rows: ResponseButton[][] = [
    [
      { label: "Italic (^I)", function: "format", args: { toggle: "italic" } },
      { label: "Bold (^B)", function: "format", args: { toggle: "bold" } },
    ],
    [{ label: "Clear formatting", function: "format", args: { changes: {} } }],
  ];

  function opened(run = vi.fn()): FormatPopup {
    const popup = new FormatPopup();
    document.body.append(popup.element);
    popup.open(rows, edge, edge, run);
    return popup;
  }

  it("shows each row of buttons", () => {
    const popup = opened();

    expect(popup.isOpen()).toBe(true);
    expect(popup.element.hidden).toBe(false);
    const shown = Array.from(popup.element.querySelectorAll(".format-popup-row")).map((row) =>
      Array.from(row.querySelectorAll("button")).map((button) => button.textContent),
    );
    expect(shown).toEqual([["Italic (^I)", "Bold (^B)"], ["Clear formatting"]]);
  });

  it("runs the chosen button and closes", () => {
    const run = vi.fn();
    const popup = opened(run);

    Array.from(popup.element.querySelectorAll("button"))
      .find((button) => button.textContent === "Bold (^B)")!
      .click();

    expect(run).toHaveBeenCalledWith(rows[0][1]);
    expect(popup.isOpen()).toBe(false);
    expect(popup.element.hidden).toBe(true);
  });

  it("keeps the editor's focus and selection when a button is pressed", () => {
    const popup = opened();
    const press = new MouseEvent("mousedown", { bubbles: true, cancelable: true });

    popup.element.querySelector("button")!.dispatchEvent(press);

    expect(press.defaultPrevented).toBe(true);
  });

  it("closes on Escape", () => {
    const popup = opened();

    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));

    expect(popup.isOpen()).toBe(false);
  });
});
