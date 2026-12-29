import type { RelatedParagraph, RelatedParagraphsResponse } from "../api/types";
import { reportError } from "../log";

/** How long the cursor rests in a passage before its related paragraphs are asked for. */
const REST_MS = 300;

/** A paragraph of a chapter; a paragraph has no id until it is saved. */
export interface Place {
  chapterId: string | null;
  paragraphId: string | null;
}

export interface RelatedParagraphsOptions {
  api: {
    getRelatedParagraphs(documentId: string, chapterId: string, paragraphId: string): Promise<RelatedParagraphsResponse>;
  };
  documentId: () => string | null;
  /** Where the caret is. */
  place: () => Place;
  titleOf: (chapterId: string) => string | null;
  /** Open a place in the editor; false when the open chapter could not be left. */
  goTo: (place: Place) => Promise<boolean>;
  isOnline: () => boolean;
}

/**
 * The bottom half of the right panel: the paragraphs of other chapters that deal with the same thing as the one under
 * the cursor, and one button that leads back through the places left by clicking them.
 */
export class RelatedParagraphs {
  readonly element: HTMLElement;

  private readonly options: RelatedParagraphsOptions;
  private documentId: string | null = null;
  /** The passage the list is about, or null when there is no list. */
  private listed: { chapterId: string; paragraphIds: Set<string>; related: RelatedParagraph[] } | null = null;
  private placesLeft: Place[] = [];
  private travelling = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private latestRequest = 0;

  constructor(options: RelatedParagraphsOptions) {
    this.options = options;
    this.element = document.createElement("section");
    this.element.className = "related-paragraphs";
    this.element.dataset.testid = "related-paragraphs";
    this.element.setAttribute("aria-label", "Related paragraphs");
    this.draw();
  }

  /** Bring the list up to date with the caret, once the caret has rested. */
  caretMoved(): void {
    const documentId = this.options.documentId();
    if (documentId !== this.documentId) {
      this.documentId = documentId;
      this.placesLeft = [];
      this.list(null);
    }
    this.cancelRequest();
    const { chapterId, paragraphId } = this.options.place();
    if (documentId === null || chapterId === null || !this.options.isOnline()) {
      this.list(null);
      return;
    }
    if (this.listed?.chapterId === chapterId && (paragraphId === null || this.listed.paragraphIds.has(paragraphId))) {
      return;
    }
    if (paragraphId === null) {
      this.list(null);
      return;
    }
    this.timer = setTimeout(() => void this.load(documentId, chapterId, paragraphId), REST_MS);
  }

  /** Forget the way back when the writer has opened a chapter by other means than this list. */
  chapterOpened(): void {
    if (!this.travelling) {
      this.placesLeft = [];
      this.draw();
    }
  }

  private cancelRequest(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.latestRequest += 1;
  }

  private async load(documentId: string, chapterId: string, paragraphId: string): Promise<void> {
    const request = this.latestRequest;
    let response: RelatedParagraphsResponse | null = null;
    try {
      response = await this.options.api.getRelatedParagraphs(documentId, chapterId, paragraphId);
    } catch (error) {
      reportError("Related paragraphs", error);
    }
    if (request !== this.latestRequest) {
      return;
    }
    this.list(
      response?.indexed
        ? { chapterId, paragraphIds: new Set([paragraphId, ...response.passage_paragraph_ids]), related: response.related }
        : null,
    );
  }

  private list(listed: typeof this.listed): void {
    this.listed = listed;
    this.draw();
  }

  private follow(paragraph: RelatedParagraph): void {
    const left = this.options.place();
    void this.travel({ chapterId: paragraph.chapter_id, paragraphId: paragraph.paragraph_id }, () => this.placesLeft.push(left));
  }

  private async travel(to: Place, onArrived: () => void): Promise<void> {
    if (this.travelling) {
      return;
    }
    this.travelling = true;
    try {
      if (await this.options.goTo(to)) {
        onArrived();
      }
    } finally {
      this.travelling = false;
      this.draw();
    }
  }

  private draw(): void {
    this.placesLeft = this.placesLeft.filter(({ chapterId }) => chapterId !== null && this.options.titleOf(chapterId) !== null);
    const back = this.placesLeft.at(-1);
    this.element.hidden = this.listed === null && back === undefined;
    this.element.replaceChildren();
    if (back !== undefined) {
      this.element.append(this.backButton(back));
    }
    if (this.listed !== null) {
      this.element.append(...this.listElements(this.listed.related));
    }
  }

  private backButton(place: Place): HTMLElement {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn--secondary related-back";
    button.dataset.testid = "related-back";
    button.textContent = `Back to ${this.options.titleOf(place.chapterId!)}`;
    button.addEventListener("click", () => void this.travel(place, () => this.placesLeft.pop()));
    return button;
  }

  private listElements(related: RelatedParagraph[]): HTMLElement[] {
    const heading = document.createElement("h2");
    heading.className = "related-heading";
    heading.textContent = related.length === 0 ? "No related paragraphs." : "Related paragraphs";
    return [heading, ...related.map((paragraph) => this.row(paragraph))];
  }

  private row(paragraph: RelatedParagraph): HTMLElement {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "related-paragraph";
    row.dataset.testid = "related-paragraph";
    const chapter = document.createElement("span");
    chapter.className = "related-chapter";
    chapter.textContent = paragraph.chapter_title;
    const quote = document.createElement("span");
    quote.textContent = paragraph.quote;
    row.append(chapter, quote);
    row.addEventListener("click", () => this.follow(paragraph));
    return row;
  }
}
