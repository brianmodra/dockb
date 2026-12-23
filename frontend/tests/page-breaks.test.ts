import { describe, expect, it } from "vitest";

import { pageBreaks, type TextBlock } from "../src/renderer/layout/pageBreaks";

/** Blocks one below the other with lines 10 high; a number is a plain paragraph of that many lines. */
function stack(...items: Array<number | (Partial<TextBlock> & { lineCount: number })>): TextBlock[] {
  let top = 0;
  return items.map((item) => {
    const block = { top, lineHeight: 10, keepWithNext: false, unbrokenHeight: 0, ...(typeof item === "number" ? { lineCount: item } : item) };
    top = block.top + block.lineCount * block.lineHeight;
    return block;
  });
}

const breaks = (height: number, blocks: TextBlock[]): number[][] => pageBreaks(blocks, height, 0).map(({ block, line }) => [block, line]);

describe("pageBreaks", () => {
  it("has none when the text fits exactly", () => {
    expect(breaks(100, stack(6, 4))).toEqual([]);
  });

  it("splits a paragraph at the last line that fits, as often as needed", () => {
    expect(breaks(100, stack(4, 24))).toEqual([[1, 6], [1, 16]]);
  });

  it("starts the next page's height at the top of its first line", () => {
    expect(breaks(100, stack(10, { top: 130, lineCount: 10 }, 5))).toEqual([[1, 0], [2, 0]]);
  });

  it("counts the space above the first block", () => {
    expect(breaks(100, stack({ top: 30, lineCount: 10 }))).toEqual([[0, 7]]);
  });

  it("leaves no single line of a paragraph at the foot or the head of a page", () => {
    expect(breaks(100, stack(9, 5))).toEqual([[1, 0]]);
    expect(breaks(100, stack(5, 6))).toEqual([[1, 4]]);
    expect(breaks(100, stack(8, 3))).toEqual([[1, 0]]);
  });

  it("keeps a heading with the text after it", () => {
    expect(breaks(100, stack(8, { lineCount: 1, keepWithNext: true }, 5))).toEqual([[1, 0]]);
  });

  it("does not split the lines beside a drop cap", () => {
    expect(breaks(100, stack(8, { lineCount: 9, unbrokenHeight: 30 }))).toEqual([[1, 0]]);
    expect(breaks(100, stack(6, { lineCount: 9, unbrokenHeight: 30 }))).toEqual([[1, 4]]);
  });

  it("goes on when a rule cannot be kept", () => {
    expect(breaks(10, stack(3))).toEqual([[0, 1], [0, 2]]);
    expect(breaks(5, stack({ lineCount: 1, keepWithNext: true }, 1))).toEqual([[1, 0]]);
  });
});
