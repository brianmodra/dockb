import { pageBreaks, type TextBlock } from "./pageBreaks";

interface MeasuredBlock extends TextBlock {
  element: HTMLElement;
  /** The block's drop cap, which stands before it, or the block itself. */
  start: HTMLElement;
}

type BreakPoint = { before: HTMLElement } | { node: Text; offset: number };

/**
 * Split each page of a `docx-preview` rendering whose text is too long for its
 * height, because `docx-preview` lets such a page grow. *pages* must be on
 * screen, so that its text can be measured.
 */
export function splitPages(pages: HTMLElement): void {
  for (const page of pages.querySelectorAll<HTMLElement>("section.docx")) {
    const article = page.querySelector<HTMLElement>("article");
    if (article !== null) {
      splitPage(page, article);
    }
  }
}

function splitPage(page: HTMLElement, article: HTMLElement): void {
  const textHeight = textAreaHeight(page, article);
  if (!(article.getBoundingClientRect().height > textHeight)) {
    return;
  }
  const blocks = measureBlocks(article);
  // All break points are found before the first change, because a change makes the browser lay out the text again.
  const points = pageBreaks(blocks, textHeight, article.getBoundingClientRect().top).map(({ block, line }) => breakPoint(blocks[block], line));
  // Working from the end keeps the earlier break points valid.
  for (const point of points.reverse()) {
    page.after(pageFrom(page, article, point));
  }
}

function textAreaHeight(page: HTMLElement, article: HTMLElement): number {
  const pageStyle = getComputedStyle(page);
  const above = article.getBoundingClientRect().top - page.getBoundingClientRect().top;
  const footer = page.querySelector<HTMLElement>(":scope > footer");
  const footerHeight = footer === null ? 0 : footer.offsetHeight + parseFloat(getComputedStyle(footer).marginBottom);
  return parseFloat(pageStyle.minHeight) - above - footerHeight - parseFloat(pageStyle.paddingBottom);
}

function measureBlocks(article: HTMLElement): MeasuredBlock[] {
  const blocks: MeasuredBlock[] = [];
  let dropCap: HTMLElement | null = null;
  for (const element of article.children as HTMLCollectionOf<HTMLElement>) {
    if (element.classList.contains("docx_dropcap")) {
      dropCap = element;
      continue;
    }
    const { top, height } = element.getBoundingClientRect();
    const lineCount = Math.max(1, Math.round(height / parseFloat(getComputedStyle(element).lineHeight)) || 1);
    blocks.push({
      element,
      start: dropCap ?? element,
      top,
      lineCount,
      lineHeight: height / lineCount || 1,
      keepWithNext: element.classList.contains("docx_heading1"),
      unbrokenHeight: dropCap === null ? 0 : dropCap.getBoundingClientRect().bottom - top,
    });
    dropCap = null;
  }
  return blocks;
}

function breakPoint(block: MeasuredBlock, line: number): BreakPoint {
  if (line === 0) {
    return { before: block.start };
  }
  const lineTop = block.top + line * block.lineHeight;
  const walker = document.createTreeWalker(block.element, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (node.length > 0 && isBelow(node, node.length - 1, lineTop)) {
      return { node, offset: firstOffsetBelow(node, lineTop) };
    }
  }
  return { before: block.start };
}

function firstOffsetBelow(node: Text, lineTop: number): number {
  let low = 0;
  let high = node.length - 1;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (isBelow(node, middle, lineTop)) {
      high = middle;
    } else {
      low = middle + 1;
    }
  }
  return low;
}

function isBelow(node: Text, offset: number, lineTop: number): boolean {
  const range = document.createRange();
  range.setStart(node, offset);
  range.setEnd(node, offset + 1);
  const { top, bottom } = range.getBoundingClientRect();
  return (top + bottom) / 2 >= lineTop;
}

/** Move everything from *point* on out of *article*, into a new page like *page*. */
function pageFrom(page: HTMLElement, article: HTMLElement, point: BreakPoint): HTMLElement {
  const range = document.createRange();
  if ("before" in point) {
    range.setStartBefore(point.before);
  } else {
    range.setStart(point.node, point.offset);
  }
  range.setEnd(article, article.childNodes.length);
  const rest = article.cloneNode(false) as HTMLElement;
  rest.append(range.extractContents());

  for (const element of rest.children as HTMLCollectionOf<HTMLElement>) {
    element.style.marginTop = "0";
    if (!element.classList.contains("docx_dropcap")) {
      break;
    }
  }
  if ("node" in point) {
    (rest.firstElementChild as HTMLElement).style.textIndent = "0";
    const before = article.lastElementChild as HTMLElement;
    if (getComputedStyle(before).textAlign === "justify") {
      before.style.textAlignLast = "justify";
    }
  }

  const next = page.cloneNode(false) as HTMLElement;
  for (const part of page.children) {
    next.append(part === article ? rest : part.cloneNode(true));
  }
  return next;
}
