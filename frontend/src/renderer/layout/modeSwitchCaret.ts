import { rawParagraphs, type RawProofreadingParagraph } from "./rawProofreading";

/**
 * Where a caret is, in terms both views share: its paragraph, by id or by place in the chapter, and the number of
 * characters the WYSIWYG view shows before it in that paragraph.
 */
export interface CaretPlace {
  paragraphId: string | null;
  paragraphIndex: number;
  offset: number;
}

/** How far down the view the caret sits, as a share of the view's height, when it is placed after a switch. */
const KEPT_INSIDE = { top: 0.1, bottom: 0.9 };

/** The place of the raw buffer position *head*; a caret outside every paragraph goes to the start of the text. */
export function rawCaretPlace(buffer: string, head: number): CaretPlace {
  const paragraph = rawParagraphs(buffer).find(({ context }) => head >= context.contentStart && head <= context.contentEnd);
  if (paragraph === undefined) {
    return { paragraphId: null, paragraphIndex: 0, offset: 0 };
  }
  const { context, starts } = paragraph;
  const index = starts.findIndex((start) => start >= head);
  const textIndex = index === -1 ? context.text.length : index;
  return {
    paragraphId: context.paragraphId,
    paragraphIndex: context.paragraphIndex,
    offset: textIndex - hiddenBackslashesBefore(context.text, textIndex),
  };
}

/** The raw buffer position of *place*, or null when the buffer has no paragraphs. */
export function rawPosOfPlace(buffer: string, place: CaretPlace): number | null {
  const paragraphs = rawParagraphs(buffer);
  const paragraph =
    paragraphs.find(({ context }) => place.paragraphId !== null && context.paragraphId === place.paragraphId) ??
    paragraphs[Math.min(place.paragraphIndex, paragraphs.length - 1)];
  return paragraph === undefined ? null : rawPosOfOffset(paragraph, place.offset);
}

/**
 * The scroll top that puts the caret *ratio* of the way down the view, the ratio kept far enough inside the view
 * that the caret's line shows.
 */
export function scrollTopKeepingCaretAt(
  view: { scrollTop: number; viewportTop: number; clientHeight: number; caretTop: number },
  ratio: number,
): number {
  const kept = Math.min(Math.max(ratio, KEPT_INSIDE.top), KEPT_INSIDE.bottom);
  return view.scrollTop + (view.caretTop - view.viewportTop) - kept * view.clientHeight;
}

function rawPosOfOffset({ context, starts }: RawProofreadingParagraph, offset: number): number {
  let shown = 0;
  for (let index = 0; index < context.text.length; index += 1) {
    if (shown >= offset && !isHiddenBackslash(context.text, index)) {
      return starts[index];
    }
    if (!isHiddenBackslash(context.text, index)) {
      shown += 1;
    }
  }
  return context.contentEnd;
}

/** A backslash that ends a line is an escape: the WYSIWYG view hides it and keeps the line break. */
function isHiddenBackslash(text: string, index: number): boolean {
  return text[index] === "\\" && text[index + 1] === "\n";
}

function hiddenBackslashesBefore(text: string, end: number): number {
  let count = 0;
  for (let index = 0; index < end; index += 1) {
    if (isHiddenBackslash(text, index)) {
      count += 1;
    }
  }
  return count;
}
