import { afterEach, describe, expect, it, vi } from "vitest";
import type { UtteranceRecordResponse } from "../src/renderer/api/types";
import {
  openSpeakerDialog,
  quoteUnchanged,
  runChangeSpeaker,
  speakerDialogLines,
  speakerEntry,
  verdictLine,
} from "../src/renderer/layout/speakerDialog";

afterEach(() => {
  document.body.replaceChildren();
});

function record(overrides: Partial<UtteranceRecordResponse> = {}): UtteranceRecordResponse {
  return {
    id: "p-42:9b3e07c51a2d:1",
    paragraph_id: "p-42",
    ordinal: 2,
    text: "Why?",
    text_hash: "e07c",
    speaker: { character_id: "c-john", title: "John", method: "model", confidence: 0.95, overrides_manual: true, reason: "John answers Mary's order" },
    superseded_manual: { character_id: "c-mary", title: "Mary" },
    other_verdicts: [{ character_id: "c-john", title: "John", method: "pronoun", confidence: 0.8, reference: "he" }],
    disputed: false,
    dispute_reason: null,
    ...overrides,
  };
}

function button(label: string): HTMLButtonElement | undefined {
  return Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']")).find(
    (candidate) => candidate.textContent === label,
  );
}

function labels(): string[] {
  return Array.from(document.querySelectorAll("[data-testid='modal-button']")).map((candidate) => candidate.textContent ?? "");
}

function input(): HTMLInputElement {
  return document.querySelector<HTMLInputElement>("[data-testid='speaker-input']")!;
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("speaker dialog text", () => {
  it("writes a verdict as title, method and reference, without its confidence", () => {
    expect(verdictLine({ character_id: "c", title: "John", method: "pronoun", confidence: 0.8, reference: "he" })).toBe('John — pronoun "he"');
    expect(verdictLine({ character_id: "unresolved", title: null, method: "unresolved", confidence: 0 })).toBe("Unknown — unresolved");
  });

  it("says how the chosen speaker was chosen, without its confidence", () => {
    const chosenByPronoun = record({
      speaker: { character_id: "c-john", title: "John", method: "pronoun", confidence: 0.8, reference: "he" },
      superseded_manual: null,
      other_verdicts: [],
    });

    expect(speakerDialogLines(chosenByPronoun)).toEqual(['Spoken by John — chosen by pronoun "he"']);
  });

  it("lists the speaker, the correction it replaced, and the other verdicts", () => {
    expect(speakerDialogLines(record())).toEqual([
      'Spoken by John — chosen by model and pronoun "he"',
      "Replaces your correction: Mary — John answers Mary's order",
    ]);
  });

  it("leaves an unresolved verdict out of the other verdicts, and drops the line when nothing else is left", () => {
    const unresolved = { character_id: "unresolved", title: null, method: "unresolved", confidence: 0 };
    const pronoun = { character_id: "c-john", title: "John", method: "pronoun", confidence: 0.8, reference: "he" };
    const chosen = { character_id: "c-ian", title: "Ian", method: "model", confidence: 0.95 };

    expect(speakerDialogLines(record({ speaker: chosen, superseded_manual: null, other_verdicts: [unresolved] }))).toEqual([
      "Spoken by Ian — chosen by model",
    ]);
    expect(speakerDialogLines(record({ speaker: chosen, superseded_manual: null, other_verdicts: [unresolved, pronoun] }))).toEqual([
      "Spoken by Ian — chosen by model",
      'Other verdicts: John — pronoun "he"',
    ]);
  });

  it("joins the other verdicts naming the chosen speaker to its line, calling a manual verdict the author's", () => {
    const manual = { character_id: "c-tobi", title: "Tobi", method: "manual", confidence: 1 };
    const model = { character_id: "c-tobi", title: "Tobi", method: "model", confidence: 0.9 };
    const pronoun = { character_id: "c-tobi", title: "Tobi", method: "pronoun", confidence: 0.8, reference: "he" };
    const other = { character_id: "c-ian", title: "Ian", method: "name", confidence: 1 };

    expect(speakerDialogLines(record({ speaker: manual, superseded_manual: null, other_verdicts: [model] }))).toEqual([
      "Spoken by Tobi — chosen by author and model",
    ]);
    expect(speakerDialogLines(record({ speaker: manual, superseded_manual: null, other_verdicts: [model, other, pronoun] }))).toEqual([
      'Spoken by Tobi — chosen by author, model and pronoun "he"',
      "Other verdicts: Ian — name",
    ]);
    expect(verdictLine(manual)).toBe("Tobi — author");
  });

  it("lists a dispute with its reason", () => {
    const disputed = record({
      speaker: { character_id: "c-mary", title: "Mary", method: "manual", confidence: 1 },
      superseded_manual: null,
      other_verdicts: [],
      disputed: true,
      dispute_reason: "John answers",
    });

    expect(speakerDialogLines(disputed)).toEqual(["Spoken by Mary — chosen by author", "Disputed: John answers"]);
  });

  it("calls an unresolved chosen speaker an unknown speaker", () => {
    const unresolved = { character_id: "unresolved", title: null, method: "unresolved", confidence: 0 };

    expect(speakerDialogLines(record({ speaker: unresolved, superseded_manual: null, other_verdicts: [] }))).toEqual(["Unknown speaker"]);
  });

  it("says when no speaker was found", () => {
    expect(speakerDialogLines(record({ speaker: null, superseded_manual: null, other_verdicts: [] }))).toEqual(["No speaker found"]);
  });

  it("compares the editor's quote with the record's, ignoring whitespace", () => {
    expect(quoteUnchanged(record({ text: "Wait. Not yet," }), " Wait.  Not\nyet, ")).toBe(true);
    expect(quoteUnchanged(record({ text: "Wait.Not yet," }), "Wait. Not yet,")).toBe(true);
    expect(quoteUnchanged(record({ text: "Wait. Not yet," }), "Wait. Not now,")).toBe(false);
  });

  it("builds the correction entry from the record's ordinal and hash", () => {
    expect(speakerEntry(record(), "Mary")).toBe("2:Mary@e07c");
  });
});

describe("openSpeakerDialog", () => {
  it("applies the matched character's title", async () => {
    const matchCharacter = vi.fn().mockResolvedValue({ id: "k1", title: "Mary Smith" });
    const choice = openSpeakerDialog({ record: record(), editorText: "Why?", matchCharacter });
    expect(input().value).toBe("John");
    input().value = "mary";
    button("Apply")!.click();

    await expect(choice).resolves.toEqual({ kind: "apply", title: "Mary Smith" });
    expect(matchCharacter).toHaveBeenCalledWith("mary");
  });

  it("asks again with a warning when the name matches nobody", async () => {
    const matchCharacter = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce({ id: "k1", title: "Mary" });
    const choice = openSpeakerDialog({ record: record(), editorText: "Why?", matchCharacter });
    input().value = "Nobody";
    button("Apply")!.click();
    await settle();

    expect(document.querySelector("[data-testid='speaker-warning']")?.textContent).toBe('No character matches "Nobody"');
    expect(input().value).toBe("Nobody");
    input().value = "Mary";
    button("Apply")!.click();
    await expect(choice).resolves.toEqual({ kind: "apply", title: "Mary" });
  });

  it("asks again when the matched title holds a comma", async () => {
    const matchCharacter = vi.fn().mockResolvedValueOnce({ id: "k1", title: "Smith, Mary" }).mockResolvedValueOnce({ id: "k2", title: "John" });
    const choice = openSpeakerDialog({ record: record(), editorText: "Why?", matchCharacter });
    button("Apply")!.click();
    await settle();

    expect(document.querySelector("[data-testid='speaker-warning']")?.textContent).toBe(
      "A title containing a comma cannot be a speaker correction",
    );
    button("Apply")!.click();
    await expect(choice).resolves.toEqual({ kind: "apply", title: "John" });
  });

  it("offers Use automatic only when the quote has a correction", async () => {
    const corrected = openSpeakerDialog({ record: record(), editorText: "Why?", matchCharacter: vi.fn() });
    expect(labels()).toEqual(["Cancel", "Use automatic", "Apply"]);
    button("Use automatic")!.click();
    await expect(corrected).resolves.toEqual({ kind: "automatic" });

    const plain = openSpeakerDialog({
      record: record({ speaker: { character_id: "c-john", title: "John", method: "name", confidence: 1 }, superseded_manual: null, other_verdicts: [] }),
      editorText: "Why?",
      matchCharacter: vi.fn(),
    });
    expect(labels()).toEqual(["Cancel", "Apply"]);
    button("Cancel")!.click();
    await expect(plain).resolves.toBeNull();
  });

  it("offers Use automatic for a current correction listed among the other verdicts", () => {
    void openSpeakerDialog({
      record: record({
        speaker: { character_id: "c-mary", title: "Mary", method: "manual", confidence: 1 },
        superseded_manual: null,
        other_verdicts: [],
      }),
      editorText: "Why?",
      matchCharacter: vi.fn(),
    });

    expect(labels()).toContain("Use automatic");
  });

  it("offers only Close for a quote with unsaved edits", async () => {
    const choice = openSpeakerDialog({ record: record(), editorText: "Why not?", matchCharacter: vi.fn() });

    expect(document.body.textContent).toContain("Save the chapter before changing this speaker");
    expect(labels()).toEqual(["Close"]);
    expect(document.querySelector("[data-testid='speaker-input']")).toBeNull();
    button("Close")!.click();
    await expect(choice).resolves.toBeNull();
  });

  it("shows the record's lines and the quote in the title", () => {
    void openSpeakerDialog({ record: record(), editorText: "Why?", matchCharacter: vi.fn() });

    expect(document.body.textContent).toContain('Speaker of "Why?"');
    expect(Array.from(document.querySelectorAll("[data-testid='speaker-line']")).map((line) => line.textContent)).toEqual(
      speakerDialogLines(record()),
    );
  });
});

describe("runChangeSpeaker", () => {
  function deps(overrides: Record<string, unknown> = {}) {
    return {
      getUtterance: vi.fn().mockResolvedValue(record()),
      utteranceText: vi.fn().mockReturnValue("Why?"),
      matchCharacter: vi.fn().mockResolvedValue({ id: "k1", title: "Mary" }),
      setSpeakerEntry: vi.fn().mockReturnValue(true),
      onMessage: vi.fn(),
      ...overrides,
    };
  }

  it("writes the chosen correction onto the record's paragraph and ordinal", async () => {
    const d = deps();
    const done = runChangeSpeaker({ utterance_id: "p-42:9b3e07c51a2d:1" }, d);
    await settle();
    button("Apply")!.click();
    await expect(done).resolves.toEqual({ kind: "apply", title: "Mary" });

    expect(d.getUtterance).toHaveBeenCalledWith("p-42:9b3e07c51a2d:1");
    expect(d.utteranceText).toHaveBeenCalledWith("p-42:9b3e07c51a2d:1");
    expect(d.setSpeakerEntry).toHaveBeenCalledWith("p-42", 2, "2:Mary@e07c");
  });

  it("removes the correction for Use automatic", async () => {
    const d = deps();
    const done = runChangeSpeaker({ utterance_id: "u" }, d);
    await settle();
    button("Use automatic")!.click();
    await expect(done).resolves.toEqual({ kind: "automatic" });

    expect(d.setSpeakerEntry).toHaveBeenCalledWith("p-42", 2, null);
  });

  it("reports a failed request and opens no dialog", async () => {
    const d = deps({ getUtterance: vi.fn().mockRejectedValue(new Error("utterance_not_found")) });

    await expect(runChangeSpeaker({ utterance_id: "u" }, d)).resolves.toBeNull();

    expect(d.onMessage).toHaveBeenCalledWith(expect.stringContaining("utterance_not_found"));
    expect(document.querySelector("[data-testid='modal-button']")).toBeNull();
    expect(d.setSpeakerEntry).not.toHaveBeenCalled();
  });

  it("ignores args without an utterance id", async () => {
    const d = deps();

    await runChangeSpeaker({}, d);

    expect(d.getUtterance).not.toHaveBeenCalled();
  });
});
