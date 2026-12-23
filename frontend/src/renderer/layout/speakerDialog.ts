/**
 * The speaker dialog: who speaks a quote, how that was decided, and a name box
 * to correct it. The record comes from `GET /api/utterances/{utterance_id}`;
 * the correction is a `data-speakers` entry the next save carries. The rules
 * are specified in `README_response_area.md` under `speaker`.
 */

import type { DialogueQuotes, UtteranceRecordResponse, UtteranceVerdict } from "../api/types";
import { reportError } from "../log";
import { openModal } from "./modals";
import { countQuoted, quotedWords, withoutWhitespace } from "./quotedText";

/** A change the writer chose in the speaker dialog: a matched character's title, nobody, somebody unknown, or the automatic speaker. */
export type SpeakerChange = { kind: "apply"; title: string } | { kind: "not-dialogue" } | { kind: "unknown" } | { kind: "automatic" };

export type SpeakerChoice = SpeakerChange | null;

export interface SpeakerDialogOptions {
  record: UtteranceRecordResponse;
  /** The editor's text of the quote now, which shows whether it has unsaved edits. */
  editorText: string;
  /** The writer's choice that the next save carries, shown in place of the record's speaker. */
  unsavedChoice?: SpeakerChoice;
  /** Match a typed name to a character, the way a POV name matches; null when none does. */
  matchCharacter: (name: string) => Promise<{ id: string; title: string } | null>;
}

interface SpeakerDialogDeps {
  matchCharacter: (name: string) => Promise<{ id: string; title: string } | null>;
  /** The quote's entry when the buffer's differs from the saved chapter's, where a null `entry` is a removal. */
  unsavedSpeakerEntry: (paragraphId: string, ordinal: number) => { entry: string | null } | null;
  setSpeakerEntry: (paragraphId: string, ordinal: number, entry: string | null) => boolean;
  onMessage: (text: string) => void;
}

export interface ChangeSpeakerDeps extends SpeakerDialogDeps {
  getUtterance: (utteranceId: string) => Promise<UtteranceRecordResponse>;
  utteranceText: (utteranceId: string) => string;
}

export interface DialogAttributionDeps extends SpeakerDialogDeps {
  listParagraphUtterances: (paragraphId: string) => Promise<UtteranceRecordResponse[]>;
  /** The kind of quote the open document puts its dialogue in. */
  dialogueQuotes: DialogueQuotes;
}

/** The character id the server gives a verdict that found no speaker; it names nobody. */
const UNRESOLVED_CHARACTER_ID = "unresolved";

/** The title a `data-speakers` entry gives a quote that nobody says. */
const NOT_DIALOGUE_TITLE = "-";

/** The title a `data-speakers` entry gives a quote whose speaker is unknown. */
const UNKNOWN_SPEAKER_TITLE = "?";

const NO_SAVED_QUOTE = "That is not a quote in the saved chapter. Select one whole quote, and save the chapter if the quote has changed.";

const COMMA_TITLE_WARNING = "A title containing a comma cannot be a speaker correction";

/** What the editor says of a choice that the next save carries. */
export function pendingSpeakerText(choice: SpeakerChange): string {
  switch (choice.kind) {
    case "apply":
      return `Spoken by ${choice.title} — correction saved with the chapter`;
    case "not-dialogue":
      return "Not dialogue — correction saved with the chapter";
    case "unknown":
      return "Unknown speaker — correction saved with the chapter";
    case "automatic":
      return "Automatic speaker after the chapter is saved";
  }
}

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
  if (isNotDialogue(speaker)) {
    return "Not dialogue — chosen by author";
  }
  if (speaker.speaker_unknown) {
    return "Unknown speaker — chosen by author";
  }
  if (speaker.character_id === UNRESOLVED_CHARACTER_ID) {
    return "Unknown speaker";
  }
  return `Spoken by ${speaker.title ?? "Unknown"} — chosen by ${listInWords([speaker, ...agreeing].map(howDecided))}`;
}

function isNotDialogue(speaker: UtteranceVerdict | null): boolean {
  return speaker?.method === "manual" && speaker.character_id === UNRESOLVED_CHARACTER_ID && !speaker.speaker_unknown;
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

/** The choice a `data-speakers` *entry* records, where null leaves the speaker automatic. */
export function choiceOfEntry(entry: string | null): SpeakerChange {
  if (entry === null) {
    return { kind: "automatic" };
  }
  const title = entry.slice(entry.indexOf(":") + 1, entry.lastIndexOf("@"));
  switch (title) {
    case NOT_DIALOGUE_TITLE:
      return { kind: "not-dialogue" };
    case UNKNOWN_SPEAKER_TITLE:
      return { kind: "unknown" };
    default:
      return { kind: "apply", title };
  }
}

/** What the dialog shows of the quote's present speaker, and the buttons that would change it. */
interface PresentSpeaker {
  lines: string[];
  title: string;
  corrected: boolean;
  notDialogue: boolean;
  markedUnknown: boolean;
}

function presentSpeaker(record: UtteranceRecordResponse, unsavedChoice: SpeakerChoice): PresentSpeaker {
  if (unsavedChoice === null) {
    return {
      lines: speakerDialogLines(record),
      title: record.speaker?.title ?? "",
      corrected: hasCorrection(record),
      notDialogue: isNotDialogue(record.speaker),
      markedUnknown: record.speaker?.speaker_unknown ?? false,
    };
  }
  return {
    lines: [pendingSpeakerText(unsavedChoice)],
    title: unsavedChoice.kind === "apply" ? unsavedChoice.title : "",
    corrected: unsavedChoice.kind !== "automatic",
    notDialogue: unsavedChoice.kind === "not-dialogue",
    markedUnknown: unsavedChoice.kind === "unknown",
  };
}

/** Ask the writer who speaks the quote, asking again while the typed name matches nobody. */
export async function openSpeakerDialog(options: SpeakerDialogOptions): Promise<SpeakerChoice> {
  const { record } = options;
  const title = `Speaker of "${record.text}"`;
  const present = presentSpeaker(record, options.unsavedChoice ?? null);
  if (!quoteUnchanged(record, options.editorText)) {
    const body = dialogLines(present.lines);
    body.append(line("Save the chapter before changing this speaker"));
    await openModal({ title, body, buttons: [{ label: "Close", value: "close", primary: true }] });
    return null;
  }

  let typed = present.title;
  let warning: string | null = null;
  for (;;) {
    const { body, input } = nameForm(present.lines, typed, warning);
    const value = await openModal({
      title,
      body,
      buttons: [
        { label: "Cancel", value: "cancel" },
        ...(present.corrected ? [{ label: "Use automatic", value: "automatic" }] : []),
        ...(present.notDialogue ? [] : [{ label: "Not dialogue", value: "not-dialogue" }]),
        ...(present.markedUnknown ? [] : [{ label: "Unknown", value: "unknown" }]),
        { label: "Apply", value: "apply", primary: true },
      ],
    });
    if (value === "automatic" || value === "not-dialogue" || value === "unknown") {
      return { kind: value };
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
  return askAndWriteSpeaker(record, deps.utteranceText(utteranceId), deps);
}

/**
 * The `dialog-attribution` button: find the selected quote among its
 * paragraph's saved quotes, which needs no speaker mark, then ask the writer
 * and write their choice into the buffer. Answers the choice that was written
 * and its quote's id, or null when nothing was.
 */
export async function dialogAttribution(
  args: unknown,
  deps: DialogAttributionDeps,
): Promise<{ choice: SpeakerChange; utteranceId: string } | null> {
  const { paragraph_id: paragraphId, text, preceding_text: precedingText } = (args ?? {}) as Record<string, unknown>;
  if (typeof text !== "string" || typeof precedingText !== "string") {
    return null;
  }
  let records: UtteranceRecordResponse[];
  try {
    records = typeof paragraphId === "string" ? await deps.listParagraphUtterances(paragraphId) : [];
  } catch (error) {
    reportError("Dialogue", error, deps.onMessage);
    return null;
  }
  const sameWords = records.filter((candidate) => quotedWords(candidate.text, deps.dialogueQuotes) === quotedWords(text, deps.dialogueQuotes));
  const record = sameWords[countQuoted(precedingText, text, deps.dialogueQuotes)];
  if (record === undefined) {
    deps.onMessage(NO_SAVED_QUOTE);
    return null;
  }
  const choice = await askAndWriteSpeaker(record, record.text, deps);
  return choice === null ? null : { choice, utteranceId: record.id };
}

async function askAndWriteSpeaker(record: UtteranceRecordResponse, editorText: string, deps: SpeakerDialogDeps): Promise<SpeakerChoice> {
  const unsaved = deps.unsavedSpeakerEntry(record.paragraph_id, record.ordinal);
  const choice = await openSpeakerDialog({
    record,
    editorText,
    unsavedChoice: unsaved && choiceOfEntry(unsaved.entry),
    matchCharacter: deps.matchCharacter,
  });
  if (choice === null) {
    return null;
  }
  return deps.setSpeakerEntry(record.paragraph_id, record.ordinal, entryFor(record, choice)) ? choice : null;
}

function entryFor(record: UtteranceRecordResponse, choice: SpeakerChange): string | null {
  switch (choice.kind) {
    case "automatic":
      return null;
    case "not-dialogue":
      return speakerEntry(record, NOT_DIALOGUE_TITLE);
    case "unknown":
      return speakerEntry(record, UNKNOWN_SPEAKER_TITLE);
    case "apply":
      return speakerEntry(record, choice.title);
  }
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

function dialogLines(lines: string[]): HTMLElement {
  const body = document.createElement("div");
  body.append(...lines.map(line));
  return body;
}

function nameForm(
  lines: string[],
  typed: string,
  warning: string | null,
): { body: HTMLElement; input: HTMLInputElement } {
  const body = dialogLines(lines);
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
