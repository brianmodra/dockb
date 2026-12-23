/** A paragraph as laid out on one endless page. Lengths share one unit. */
export interface TextBlock {
  top: number;
  lineHeight: number;
  lineCount: number;
  /** The block may not be the last on its page. */
  keepWithNext: boolean;
  /** How much of the block's top may not be split, for the lines beside a drop cap. */
  unbrokenHeight: number;
}

/** A page starts at *line* of *block*. */
export interface PageBreak {
  block: number;
  line: number;
}

/** Allows for the rounding of measured lengths. */
const TOLERANCE = 0.5;

/**
 * Where new pages start when *blocks* fill pages whose text area is *pageHeight*
 * high. The first page's text area starts at *firstPageTop*, which is above the
 * first block when that block has space before it.
 */
export function pageBreaks(blocks: TextBlock[], pageHeight: number, firstPageTop: number): PageBreak[] {
  const breaks: PageBreak[] = [];
  let start: PageBreak = { block: 0, line: 0 };
  let index = 0;
  while (index < blocks.length) {
    const block = blocks[index];
    const first = blocks[start.block];
    const pageTop = breaks.length === 0 ? firstPageTop : first.top + start.line * first.lineHeight;
    const pageEnd = pageTop + pageHeight + TOLERANCE;
    const fittingLines = Math.floor((pageEnd - block.top) / block.lineHeight);
    if (fittingLines >= block.lineCount) {
      index += 1;
      continue;
    }
    start = nextPageStart(blocks, start, index, fittingLines);
    if (start.block === blocks.length) {
      break;
    }
    breaks.push(start);
    index = start.block;
  }
  return breaks;
}

function nextPageStart(blocks: TextBlock[], start: PageBreak, index: number, fittingLines: number): PageBreak {
  const block = blocks[index];
  const firstLine = start.block === index ? start.line : 0;
  const isLastLineAlone = fittingLines === block.lineCount - 1;
  const line = isLastLineAlone ? fittingLines - 1 : fittingLines;
  const isFirstLineAlone = line < 2;
  if (line > firstLine && !isFirstLineAlone && line * block.lineHeight >= block.unbrokenHeight) {
    return { block: index, line };
  }
  if (index === start.block) {
    const nextLine = Math.max(fittingLines, firstLine + 1);
    return nextLine < block.lineCount ? { block: index, line: nextLine } : { block: index + 1, line: 0 };
  }
  let kept = index;
  while (kept > start.block && blocks[kept - 1].keepWithNext) {
    kept -= 1;
  }
  return { block: kept > start.block ? kept : index, line: 0 };
}
