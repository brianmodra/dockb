import { frontMatterFields } from "./characterHeader";
import { chapterBody, sceneBreakLine } from "./wysiwyg";

export function countWords(text: string): number {
  const trimmed = text.trim();
  return trimmed === "" ? 0 : trimmed.split(/\s+/).length;
}

/** The chapter list values that can be read from a chapter's own file text. */
export function chapterListValues(chapterText: string): { pov: string | null; word_count: number } {
  return {
    pov: frontMatterFields(chapterText).pov ?? null,
    word_count: countWords(
      chapterBody(chapterText)
        .split("\n")
        .filter((line) => !sceneBreakLine(line))
        .join("\n"),
    ),
  };
}
