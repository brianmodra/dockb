import type { WordNote, WordNotesResponse } from "../api/types";
import { reportError } from "../log";

/** A paragraph's notes by its text; undefined while the server has not answered for that text. */
export type WordNotesFor = (text: string) => WordNote[] | undefined;

export interface WordNotesControllerOptions {
  api: { getWordNotes(paragraphs: string[], language: string): Promise<WordNotesResponse> };
  target: {
    paragraphTexts(): string[];
    setWordNotes(notesFor: WordNotesFor): void;
  };
  language: () => string;
  onMessage?: (text: string) => void;
  debounceMs?: number;
}

/**
 * Keeps the words of the open chapter that deserve a second look marked as the writer types. Notes
 * are kept by paragraph text, so a pause asks only about paragraphs that changed, and an answer can
 * never land on text it was not given for.
 */
export class WordNotesController {
  private readonly options: WordNotesControllerOptions;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private known = new Map<string, WordNote[]>();
  private knownLanguage = "";
  private asking = false;
  private failed = false;

  constructor(options: WordNotesControllerOptions) {
    this.options = options;
  }

  /** Bring the marks up to date once the writer pauses. */
  schedule(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
    }
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.refresh();
    }, this.options.debounceMs ?? 500);
  }

  private async refresh(): Promise<void> {
    const language = this.options.language();
    const texts = new Set(this.options.target.paragraphTexts().filter((text) => text.trim() !== ""));
    const kept = language === this.knownLanguage ? [...this.known].filter(([text]) => texts.has(text)) : [];
    this.known = new Map(kept);
    this.knownLanguage = language;
    this.show();
    const unknown = [...texts].filter((text) => !this.known.has(text));
    if (unknown.length === 0 || this.asking) {
      return;
    }
    this.asking = true;
    try {
      const { paragraphs } = await this.options.api.getWordNotes(unknown, language);
      this.failed = false;
      if (language === this.knownLanguage) {
        unknown.forEach((text, index) => this.known.set(text, paragraphs[index] ?? []));
        this.show();
      }
    } catch (error) {
      if (!this.failed) {
        reportError("Mark words", error, this.options.onMessage);
      }
      this.failed = true;
      return;
    } finally {
      this.asking = false;
    }
    // Text typed while the server was answering has had no request of its own.
    await this.refresh();
  }

  private show(): void {
    const known = this.known;
    this.options.target.setWordNotes((text) => known.get(text));
  }
}
