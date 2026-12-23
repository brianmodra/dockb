import { pendingSpeakerText, type SpeakerChange } from "./speakerDialog";
import { createSpinner } from "./spinner";
import type { WysiwygDiagnostic } from "./wysiwyg";

export const PROOFREADING_REPLACE_FUNCTION = "proofreading-replace";
export const PROOFREADING_ADD_WORD_FUNCTION = "proofreading-add-word";
export const PROOFREADING_FIX_PAIR_FUNCTION = "proofreading-fix-pair";
export const SAVE_CHAPTER_FUNCTION = "save-chapter";
export const CHANGE_SPEAKER_FUNCTION = "change-speaker";
export const DIALOG_ATTRIBUTION_FUNCTION = "dialog-attribution";

export interface ResponseButton {
  label: string;
  function: string;
  args?: unknown;
}

export interface ResponseObject {
  text?: string;
  button?: ResponseButton;
}

export type ResponseFunctions = Record<string, (args: unknown) => void>;

export interface ResponseAreaOptions {
  functions?: ResponseFunctions;
}

function isResponseButton(value: unknown): value is ResponseButton {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const button = value as Record<string, unknown>;
  return typeof button.label === "string" && typeof button.function === "string";
}

function isResponseObject(value: unknown): value is ResponseObject {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const object = value as Record<string, unknown>;
  if (typeof object.text === "string") {
    return true;
  }
  return "button" in object && isResponseButton(object.button);
}

/** The caret note for a quote: who speaks it, and the button that opens the speaker dialog. */
export function speakerNoteObjects(title: string, utteranceId: string): ResponseObject[] {
  return [
    { text: title ? `Spoken by ${title}` : "Speaker unknown" },
    { button: { label: "Change speaker", function: CHANGE_SPEAKER_FUNCTION, args: { utterance_id: utteranceId } } },
  ];
}

/**
 * The caret note of a quote whose corrected speaker is not yet saved. The quote's
 * mark names its old speaker until the chapter is saved, so the
 * note names the correction instead.
 */
export function pendingSpeakerNoteObjects(choice: SpeakerChange, utteranceId: string): ResponseObject[] {
  return [
    { text: pendingSpeakerText(choice) },
    { button: { label: "Change speaker", function: CHANGE_SPEAKER_FUNCTION, args: { utterance_id: utteranceId } } },
  ];
}

/**
 * Parse the model's reply as the response syntax — an array of objects whose
 * fields name only `text` strings or `button` controls. A reply that is not
 * response syntax (JSON, the response array, or any item) parses as null, and
 * the caller falls back to showing it as plain text.
 */
export function parseResponseReply(reply: string): ResponseObject[] | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(reply);
  } catch {
    return null;
  }
  const objects = typeof parsed === "object" && parsed !== null && "response" in parsed
    ? (parsed as { response: unknown }).response
    : parsed;
  if (!Array.isArray(objects)) {
    return null;
  }
  return objects.every(isResponseObject) ? objects : null;
}

/** The server's rules for a quote that opens inside an open quotation of the same kind, in `services/nested_quotes.py`. */
export const NESTED_QUOTE_RULES = ["NESTED_DOUBLE_QUOTE", "NESTED_SINGLE_QUOTE"];

/**
 * Build the response-area objects for a right-clicked diagnostic: a line naming
 * the word and its message, then the replacement buttons, a quote-pair fix when
 * the diagnostic carries one, and Add to dictionary unless the diagnostic is
 * about quotes rather than a word.
 */
export function proofreadingActionObjects(diagnostic: WysiwygDiagnostic): ResponseObject[] {
  const replacements = diagnostic.replacements.slice(0, 5).map((replacement) => ({
    button: {
      label: replacement,
      function: PROOFREADING_REPLACE_FUNCTION,
      args: { replacement },
    },
  }));
  const pair = diagnostic.pair
    ? [{ button: { label: "Fix \u201c \u2026 \u201d", function: PROOFREADING_FIX_PAIR_FUNCTION } }]
    : [];
  const addWord =
    NESTED_QUOTE_RULES.includes(diagnostic.rule_id)
      ? []
      : [
          {
            button: {
              label: "Add to dictionary",
              function: PROOFREADING_ADD_WORD_FUNCTION,
              args: { word: diagnostic.word },
            },
          },
        ];
  return [{ text: `"${diagnostic.word}" — ${diagnostic.message}` }, ...replacements, ...pair, ...addWord];
}

/**
 * The unsaved-changes notice: a line naming how many edits the open chapter has
 * accumulated since it was last saved, followed by a button that saves it. The
 * caller shows it in the response area without moving focus there.
 */
export function unsavedChangesObjects(count: number): ResponseObject[] {
  return [
    { text: `The chapter has ${count} unsaved changes` },
    { button: { label: "Save chapter", function: SAVE_CHAPTER_FUNCTION } },
  ];
}

/** What covers the strip for a while, a line for each newline: the hover note if there is one, or else the caret note. */
interface CoverNotes {
  hover: string | null;
  caret: string | null;
}

/**
 * The panel strip between the log and the chat box that answers a submitted
 * prompt: a spinner line while the model is working, then the parsed response.
 * Children are built with `createElement`/`textContent` only — the reply comes
 * from outside the editor and never enters the DOM as markup.
 */
export class ResponseArea {
  readonly element: HTMLElement;

  private readonly functions: ResponseFunctions;
  private menuActive = false;
  private onDismiss: (() => void) | null = null;
  /** Whether the strip holds something the writer is waiting for or choosing from. */
  private inUse = false;
  private covering: { notes: CoverNotes; lines: HTMLElement[]; covered: ChildNode[]; wasHidden: boolean } | null = null;

  constructor(options: ResponseAreaOptions = {}) {
    this.functions = options.functions ?? {};
    this.element = document.createElement("div");
    this.element.dataset.testid = "panel-response";
    this.element.className = "response-area";
    this.element.hidden = true;
    this.element.addEventListener("keydown", (event) => this.onKeydown(event));
  }

  showSpinner(): void {
    this.menuActive = false;
    this.onDismiss = null;
    this.inUse = true;
    this.showSpinnerIn(this.element);
  }

  show(objects: ResponseObject[]): void {
    this.menuActive = false;
    this.onDismiss = null;
    this.render(objects);
  }

  /**
   * Show *objects* as a keyboard-navigable menu: the first button takes focus,
   * arrow keys move the highlight between buttons, Enter activates the focused
   * one, and Escape (or an activation) runs *onDismiss*.
   */
  showMenu(objects: ResponseObject[], onDismiss?: () => void): void {
    this.render(objects);
    this.menuActive = true;
    this.inUse = true;
    this.onDismiss = onDismiss ?? null;
    this.element.querySelector<HTMLButtonElement>("button")?.focus();
  }

  /**
   * List the commands that the word typed in the chat box could complete to,
   * with the one at *highlighted* marked. Focus stays in the chat box, which
   * moves the highlight and takes the choice.
   */
  showCompletions(names: readonly string[], highlighted: number): void {
    this.menuActive = false;
    this.onDismiss = null;
    this.inUse = true;
    this.element.replaceChildren(
      ...names.map((name, index) => {
        const line = document.createElement("div");
        line.className = index === highlighted ? "response-line command-completion is-highlighted" : "response-line command-completion";
        line.dataset.testid = "command-completion";
        line.textContent = name;
        return line;
      }),
    );
    this.element.hidden = false;
  }

  /** Cover what the strip holds with the lines of *text*. Answers false, changing nothing, while the strip is in use. */
  showHoverNote(text: string): boolean {
    return this.cover({ hover: text });
  }

  clearHoverNote(): void {
    this.cover({ hover: null });
  }

  /** As `showHoverNote`, for the text at the caret; a hover note is drawn in its place until it is cleared. */
  coverWithCaretNote(text: string): boolean {
    return this.cover({ caret: text });
  }

  clearCaretCover(): void {
    this.cover({ caret: null });
  }

  isCoveredByCaretNote(): boolean {
    return this.currentNotes().caret !== null;
  }

  /** What the cover is to say; nothing once something newer has replaced the cover. */
  private currentNotes(): CoverNotes {
    const replaced = this.covering !== null && this.covering.lines[0].parentElement !== this.element;
    return this.covering === null || replaced ? { hover: null, caret: null } : this.covering.notes;
  }

  /** Draw the cover again with *change* made to what it says, or uncover the strip when that leaves nothing. */
  private cover(change: Partial<CoverNotes>): boolean {
    const shown = this.currentNotes();
    const notes = { ...shown, ...change };
    if (this.covering !== null && (shown.hover ?? shown.caret) !== null) {
      this.element.replaceChildren(...this.covering.covered);
      this.element.hidden = this.covering.wasHidden;
    }
    this.covering = null;
    const text = notes.hover ?? notes.caret;
    if (text === null || this.inUse) {
      return false;
    }
    const lines = text.split("\n").map((lineText) => {
      const line = document.createElement("div");
      line.className = "response-line";
      line.textContent = lineText;
      return line;
    });
    this.covering = { notes, lines, covered: [...this.element.childNodes], wasHidden: this.element.hidden };
    this.element.replaceChildren(...lines);
    this.element.hidden = false;
    return true;
  }

  clear(): void {
    this.inUse = false;
    this.menuActive = false;
    this.onDismiss = null;
    this.element.replaceChildren();
    this.element.hidden = true;
  }

  private render(objects: ResponseObject[]): void {
    this.inUse = false;
    this.element.replaceChildren();
    for (const object of objects) {
      if (object.text !== undefined) {
        const line = document.createElement("div");
        line.className = "response-line";
        line.textContent = object.text;
        this.element.append(line);
      }
      if (object.button !== undefined) {
        this.element.append(this.button(object.button));
      }
    }
    this.element.hidden = false;
  }

  /** Run the registered function *spec* names, as a click on its button in the strip would. */
  run(spec: ResponseButton): void {
    this.functions[spec.function]?.(spec.args);
  }

  private button(spec: ResponseButton): HTMLButtonElement {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn--secondary";
    button.textContent = spec.label;
    const handler = this.functions[spec.function];
    if (handler) {
      button.setAttribute("data-testid", "response-button");
      button.addEventListener("click", () => {
        const onDismiss = this.menuActive ? this.onDismiss : null;
        if (this.menuActive) {
          this.menuActive = false;
          this.onDismiss = null;
        }
        handler(spec.args);
        const openedAnotherMenu = this.menuActive;
        if (onDismiss && !openedAnotherMenu) {
          this.clear();
          onDismiss();
        }
      });
    } else {
      button.disabled = true;
    }
    return button;
  }

  private onKeydown(event: KeyboardEvent): void {
    if (!this.menuActive) {
      return;
    }
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      this.moveFocus(-1);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      this.moveFocus(1);
    } else if (event.key === "Enter") {
      const active = document.activeElement;
      if (active instanceof HTMLButtonElement && this.element.contains(active)) {
        event.preventDefault();
        active.click();
      }
    } else if (event.key === "Escape") {
      event.preventDefault();
      this.dismiss();
    }
  }

  private moveFocus(direction: 1 | -1): void {
    const buttons = Array.from(this.element.querySelectorAll<HTMLButtonElement>("button"));
    if (buttons.length === 0) {
      return;
    }
    const current = document.activeElement;
    const index = current instanceof HTMLButtonElement ? buttons.indexOf(current) : -1;
    const next = index === -1 ? 0 : Math.max(0, Math.min(buttons.length - 1, index + direction));
    buttons[next].focus();
  }

  private dismiss(): void {
    if (!this.menuActive) {
      return;
    }
    this.menuActive = false;
    const onDismiss = this.onDismiss;
    this.onDismiss = null;
    this.clear();
    onDismiss?.();
  }

  private showSpinnerIn(area: HTMLElement): void {
    area.replaceChildren();
    const spinner = document.createElement("div");
    spinner.className = "response-spinner";
    spinner.dataset.testid = "response-spinner";
    spinner.setAttribute("aria-busy", "true");
    spinner.append(createSpinner(), "waiting for the model");
    area.append(spinner);
    area.hidden = false;
  }
}
