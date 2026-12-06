/**
 * Places in the raw markdown buffer named by paragraph, so a remembered
 * cursor survives text changing elsewhere in the chapter. A paragraph is the
 * text between its `<span data-par-id="…">` line and the `</span>` line; a
 * place outside every span is named by its offset into the whole buffer.
 */

import type { TextPoint } from "../state/chapterViewStore";

const PARAGRAPH_SPAN = /<span data-par-id="([^"]*)"[^>]*>\n([\s\S]*?)\n<\/span>/g;

interface ParagraphBody {
  id: string;
  start: number;
  end: number;
}

function paragraphBodies(text: string): ParagraphBody[] {
  const bodies: ParagraphBody[] = [];
  for (const match of text.matchAll(PARAGRAPH_SPAN)) {
    const start = (match.index ?? 0) + match[0].length - match[2].length - "\n</span>".length;
    bodies.push({ id: match[1], start, end: start + match[2].length });
  }
  return bodies;
}

export function rawPointAt(text: string, pos: number): TextPoint {
  const body = paragraphBodies(text).find((candidate) => pos >= candidate.start && pos <= candidate.end);
  return body ? { paragraph_id: body.id, offset: pos - body.start } : { paragraph_id: null, offset: pos };
}

/** The buffer position of *point*, or null when its paragraph is no longer in the buffer. */
export function rawPosOf(text: string, point: TextPoint): number | null {
  if (point.paragraph_id === null) {
    return Math.min(Math.max(point.offset, 0), text.length);
  }
  const body = paragraphBodies(text).find((candidate) => candidate.id === point.paragraph_id);
  if (!body) {
    return null;
  }
  return body.start + Math.min(Math.max(point.offset, 0), body.end - body.start);
}
