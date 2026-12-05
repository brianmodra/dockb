/**
 * The speaker dialog: who speaks a quote, how that was decided, and a name box
 * to correct it. The record comes from `GET /api/utterances/{utterance_id}`;
 * the correction is a `data-speakers` entry the next save carries. The rules
 * are specified in `README_response_area.md` under `speaker`.
 */

import type { UtteranceRecordResponse, UtteranceVerdict } from "../api/types";
import { reportError } from "../log";
import { openModal } from "./modals";

/** What the writer chose in the speaker dialog: a matched character's title, the automatic speaker, or nothing. */
export type SpeakerChoice = { kind: "apply"; title: string } | { kind: "automatic" } | null;

export interface SpeakerDialogOptions {
  record: UtteranceRecordResponse;
  /** The editor's text of the quote now, which shows whether it has unsaved edits. */
  editorText: string;
  /** Match a typed name to a character, the way a POV name matches; null when none does. */
  matchCharacter: (name: string) => Promise<{ id: string; title: string } | null>;
}

export interface ChangeSpeakerDeps {
  getUtterance: (utteranceId: string) => Promise<UtteranceRecordResponse>;
  utteranceText: (utteranceId: string) => string;
  matchCharacter: (name: string) => Promise<{ id: string; title: string } | null>;
  setSpeakerEntry: (paragraphId: string, ordinal: number, entry: string | null) => boolean;
  onMessage: (text: string) => void;
}

/** The character id the server gives a verdict that found no speaker; it names nobody. */
const UNRESOLVED_CHARACTER_ID = "unresolved";

const COMMA_TITLE_WARNING = "A title containing a comma cannot be a speaker correction";

/** The lines the dialog shows above the name box: the chosen speaker and the evidence beside it. */
export function speakerDialogLines(record: UtteranceRecordResponse): string[] {
  const speaker = record.speaker;
  const agreeing = record.other_verdicts.filter((verdict) => speaker !== null && verdict.character_id === speaker.character_id);
  const lines = [chosenSpeakerLine(speaker, agreeing)];
  if (record.superseded_manual) {
    const reason = record.speaker?.reason ? ` — ${record.speaker.reason}` : "";
    lines.push(`Replaces your correction: ${record.superseded_manual.title ?? "Unknown"}${reason}`);
  }
  if (record.disputed) {
    lines.push(record.dispute_reason ? `Disputed: ${record.dispute_reason}` : "Disputed");
  }
  const otherVerdicts = record.other_verdicts.filter(
    (verdict) => verdict.character_id !== UNRESOLVED_CHARACTER_ID && !agreeing.includes(verdict),
  );
  if (otherVerdicts.length > 0) {
    lines.push(`Other verdicts: ${otherVerdicts.map(verdictLine).join("; ")}`);
  }
  return lines;
}

/** One verdict as a line of the dialog: title, method and any reference. */
export function verdictLine(verdict: UtteranceVerdict): string {
  return `${verdict.title ?? "Unknown"} — ${howDecided(verdict)}`;
}

function chosenSpeakerLine(speaker: UtteranceVerdict | null, agreeing: UtteranceVerdict[]): string {
  if (speaker === null) {
    return "No speaker found";
  }
  if (speaker.character_id === UNRESOLVED_CHARACTER_ID) {
    return "Unknown speaker";
  }
  return `Spoken by ${speaker.title ?? "Unknown"} — chosen by ${listInWords([speaker, ...agreeing].map(howDecided))}`;
}

function listInWords(items: string[]): string {
  return items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

/** The writer's own correction is stored as the `manual` method but shown as the author's. */
function methodName(method: string): string {
  return method === "manual" ? "author" : method;
}

function howDecided(verdict: UtteranceVerdict): string {
  const method = methodName(verdict.method);
  return verdict.reference ? `${method} "${verdict.reference}"` : method;
}

/** Whether the editor's text of the quote is still the text the record was made from. */
export function quoteUnchanged(record: UtteranceRecordResponse, editorText: string): boolean {
  return withoutWhitespace(editorText) === withoutWhitespace(record.text);
}

/** The `data-speakers` entry for a correction of *record* to *title*. */
export function speakerEntry(record: UtteranceRecordResponse, title: string): string {
  return `${record.ordinal}:${title}@${record.text_hash}`;
}

/** Ask the writer who speaks the quote, asking again while the typed name matches nobody. */
export async function openSpeakerDialog(options: SpeakerDialogOptions): Promise<SpeakerChoice> {
  const { record } = options;
  const title = `Speaker of "${record.text}"`;
  if (!quoteUnchanged(record, options.editorText)) {
    const body = dialogLines(record);
    body.append(line("Save the chapter before changing this speaker"));
    await openModal({ title, body, buttons: [{ label: "Close", value: "close", primary: true }] });
    return null;
  }

  let typed = record.speaker?.title ?? "";
  let warning: string | null = null;
  for (;;) {
    const { body, input } = nameForm(record, typed, warning);
    const value = await openModal({
      title,
      body,
      buttons: [
        { label: "Cancel", value: "cancel" },
        ...(hasCorrection(record) ? [{ label: "Use automatic", value: "automatic" }] : []),
        { label: "Apply", value: "apply", primary: true },
      ],
    });
    if (value === "automatic") {
      return { kind: "automatic" };
    }
    if (value !== "apply") {
      return null;
    }
    typed = input.value;
    const name = typed.trim();
    const match = name ? await options.matchCharacter(name) : null;
    if (match === null) {
      warning = `No character matches "${name}"`;
    } else if (match.title.includes(",")) {
      warning = COMMA_TITLE_WARNING;
    } else {
      return { kind: "apply", title: match.title };
    }
  }
}

/**
 * The `change-speaker` button: fetch the quote's record, ask the writer, and
 * write their choice into the buffer. Answers the choice that was written, or
 * null when nothing was.
 */
export async function runChangeSpeaker(args: unknown, deps: ChangeSpeakerDeps): Promise<SpeakerChoice> {
  const utteranceId = typeof args === "object" && args !== null ? (args as { utterance_id?: unknown }).utterance_id : undefined;
  if (typeof utteranceId !== "string" || utteranceId === "") {
    return null;
  }
  let record: UtteranceRecordResponse;
  try {
    record = await deps.getUtterance(utteranceId);
  } catch (error) {
    reportError("Change speaker", error, deps.onMessage);
    return null;
  }
  const choice = await openSpeakerDialog({
    record,
    editorText: deps.utteranceText(utteranceId),
    matchCharacter: deps.matchCharacter,
  });
  if (choice === null) {
    return null;
  }
  const written = deps.setSpeakerEntry(record.paragraph_id, record.ordinal, choice.kind === "apply" ? speakerEntry(record, choice.title) : null);
  return written ? choice : null;
}

function withoutWhitespace(text: string): string {
  return text.replace(/\s+/g, "");
}

/** Whether the quote holds a writer's correction, current or superseded, which **Use automatic** removes. */
function hasCorrection(record: UtteranceRecordResponse): boolean {
  return (
    record.speaker?.method === "manual" ||
    record.superseded_manual !== null ||
    record.other_verdicts.some((verdict) => verdict.method === "manual")
  );
}

function line(text: string): HTMLElement {
  const element = document.createElement("div");
  element.dataset.testid = "speaker-line";
  element.textContent = text;
  return element;
}

function dialogLines(record: UtteranceRecordResponse): HTMLElement {
  const body = document.createElement("div");
  body.append(...speakerDialogLines(record).map(line));
  return body;
}

function nameForm(
  record: UtteranceRecordResponse,
  typed: string,
  warning: string | null,
): { body: HTMLElement; input: HTMLInputElement } {
  const body = dialogLines(record);
  const input = document.createElement("input");
  input.className = "modal-input";
  input.dataset.testid = "speaker-input";
  input.type = "text";
  input.value = typed;
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      const buttons = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"));
      buttons.find((candidate) => candidate.textContent === "Apply")?.click();
    }
  });
  const label = document.createElement("label");
  label.className = "modal-field-label";
  label.textContent = "Character";
  label.append(input);
  body.append(label);
  if (warning !== null) {
    const warningLine = document.createElement("div");
    warningLine.className = "modal-warning";
    warningLine.dataset.testid = "speaker-warning";
    warningLine.textContent = warning;
    body.append(warningLine);
  }
  queueMicrotask(() => input.focus());
  return { body, input };
}
