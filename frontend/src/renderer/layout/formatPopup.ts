import type { DialogueQuotes } from "../api/types";
import { enclosingQuote } from "./quotedText";
import { DIALOG_ATTRIBUTION_FUNCTION, type ResponseButton } from "./responseArea";
import type { FormatPatch, FormatToggle, ParagraphLayout, ScreenEdge, SelectionContext } from "./wysiwyg";

export interface PopupSize {
  width: number;
  height: number;
}

export interface PopupPlacement {
  left: number;
  top: number;
  below: boolean;
}

/** The space between the popup and the line of text it sits by, in pixels. */
const POPUP_GAP = 4;

const FONT_ROW: ReadonlyArray<{ label: string; args: { toggle: FormatToggle } | { changes: FormatPatch } }> = [
  { label: "Italic (^I)", args: { toggle: "italic" } },
  { label: "Bold (^B)", args: { toggle: "bold" } },
  { label: "Underline (^U)", args: { toggle: "underline" } },
  { label: "Monospace", args: { changes: { family: "monospace" } } },
  { label: "Normal font", args: { changes: { style: "", weight: "", family: "", decoration: "" } } },
];

const SIZE_ROW: ReadonlyArray<{ label: string; args: { changes: FormatPatch } }> = [
  { label: "Large", args: { changes: { size: "1.5em" } } },
  { label: "Small", args: { changes: { size: "0.75em" } } },
  { label: "Normal size", args: { changes: { size: "1em" } } },
];

const CLEAR_FORMATTING: ResponseButton = {
  label: "Clear formatting",
  function: "format",
  args: { changes: { style: "", weight: "", family: "", decoration: "", size: "1em" } },
};

const QUOTE_CHOICES: ReadonlyArray<{ layout: ParagraphLayout; label: string }> = [
  { layout: { kind: "quoted", variant: "reading" }, label: "Quote paragraph (as being read)" },
  { layout: { kind: "quoted", variant: "writing" }, label: "Quote paragraph (as being written)" },
];

function quoteRow(context: SelectionContext): ResponseButton[] {
  if (!context.wholeParagraph) {
    return [];
  }
  const point = (place: SelectionContext["start"]) => ({
    paragraph_id: place.paragraphId,
    paragraph_index: place.paragraphIndex,
    sentence_index: place.sentenceIndex,
    offset: place.offset,
  });
  return QUOTE_CHOICES.filter(
    (choice) => choice.layout.kind !== context.layout.kind || choice.layout.variant !== context.layout.variant,
  ).map((choice) => ({
    label: choice.label,
    function: "quote",
    args: {
      layout: choice.layout,
      paragraph_ids: context.paragraphIds,
      paragraph_indexes: context.paragraphIndexes,
      start: point(context.start),
      end: point(context.end),
      text: context.text,
    },
  }));
}

function dialogueRow(context: SelectionContext, quotesUsed: DialogueQuotes): ResponseButton[] {
  const quote = enclosingQuote(context.precedingText, context.text, context.followingText, quotesUsed);
  if (quote === null) {
    return [];
  }
  return [
    {
      label: "Dialogue",
      function: DIALOG_ATTRIBUTION_FUNCTION,
      args: { paragraph_id: context.paragraphIds[0], text: quote.text, preceding_text: quote.precedingText },
    },
  ];
}

/**
 * The formatting popup's rows for a selection: fonts, sizes, the quote
 * layouts a whole paragraph could take, Clear formatting, and Dialogue when the
 * selection is in a quote of the kind the document uses. A row with nothing to offer is left out.
 */
export function selectionPopupRows(context: SelectionContext, quotesUsed: DialogueQuotes): ResponseButton[][] {
  const rows: ResponseButton[][] = [
    FONT_ROW.map((choice) => ({ label: choice.label, function: "format", args: choice.args })),
    SIZE_ROW.map((choice) => ({ label: choice.label, function: "format", args: choice.args })),
    quoteRow(context),
    [CLEAR_FORMATTING],
    dialogueRow(context, quotesUsed),
  ];
  return rows.filter((row) => row.length > 0);
}

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(value, high));
}

/**
 * Where a popup of *size* goes: above the selection's first line, or under its
 * last line when the top of the window leaves no room above, and always inside
 * the window.
 */
export function popupPlacement(size: PopupSize, first: ScreenEdge, last: ScreenEdge, viewport: PopupSize): PopupPlacement {
  const above = first.top - size.height - POPUP_GAP;
  const below = above < 0;
  const anchor = below ? last : first;
  return {
    left: clamp(anchor.left, 0, viewport.width - size.width),
    top: clamp(below ? last.bottom + POPUP_GAP : above, 0, viewport.height - size.height),
    below,
  };
}

/** The popup of formatting buttons that sits by selected text in the WYSIWYG editor. */
export class FormatPopup {
  readonly element: HTMLElement;
  private readonly onKeydown = (event: KeyboardEvent): void => {
    if (event.key === "Escape") {
      this.close();
    }
  };

  constructor() {
    this.element = document.createElement("div");
    this.element.className = "format-popup";
    this.element.dataset.testid = "format-popup";
    this.element.hidden = true;
    // A press on the popup would otherwise take focus from the editor, and
    // with it the selection the buttons act on.
    this.element.addEventListener("mousedown", (event) => event.preventDefault());
  }

  open(rows: ResponseButton[][], first: ScreenEdge, last: ScreenEdge, run: (button: ResponseButton) => void): void {
    this.element.replaceChildren(
      ...rows.map((row) => {
        const line = document.createElement("div");
        line.className = "format-popup-row";
        line.append(...row.map((spec) => this.button(spec, run)));
        return line;
      }),
    );
    this.element.hidden = false;
    const placement = popupPlacement(
      { width: this.element.offsetWidth, height: this.element.offsetHeight },
      first,
      last,
      { width: window.innerWidth, height: window.innerHeight },
    );
    this.element.style.left = `${placement.left}px`;
    this.element.style.top = `${placement.top}px`;
    document.addEventListener("keydown", this.onKeydown);
  }

  close(): void {
    this.element.hidden = true;
    document.removeEventListener("keydown", this.onKeydown);
  }

  isOpen(): boolean {
    return !this.element.hidden;
  }

  private button(spec: ResponseButton, run: (button: ResponseButton) => void): HTMLButtonElement {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "format-popup-button";
    button.textContent = spec.label;
    button.addEventListener("click", () => {
      this.close();
      run(spec);
    });
    return button;
  }
}
