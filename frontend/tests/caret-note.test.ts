import { afterEach, describe, expect, it } from "vitest";
import { AppLayout } from "../src/renderer/layout/layout";
import { CHANGE_SPEAKER_FUNCTION, pendingSpeakerNoteObjects, speakerNoteObjects } from "../src/renderer/layout/responseArea";

afterEach(() => {
  document.body.replaceChildren();
});

function strip(layout: AppLayout): HTMLElement {
  return layout.element.querySelector<HTMLElement>('[data-testid="panel-response"]')!;
}

describe("speakerNoteObjects", () => {
  it("names the speaker and offers the speaker dialog for the quote", () => {
    expect(speakerNoteObjects("Mary", "u-1")).toEqual([
      { text: "Spoken by Mary" },
      { button: { label: "Change speaker", function: CHANGE_SPEAKER_FUNCTION, args: { utterance_id: "u-1" } } },
    ]);
  });

  it("says the speaker is unknown for an empty title", () => {
    expect(speakerNoteObjects("", "u-1")[0]).toEqual({ text: "Speaker unknown" });
  });
});

describe("pendingSpeakerNoteObjects", () => {
  it("names the corrected speaker until the chapter is saved", () => {
    expect(pendingSpeakerNoteObjects({ kind: "apply", title: "Mary" }, "u-1")).toEqual([
      { text: "Spoken by Mary — correction saved with the chapter" },
      { button: { label: "Change speaker", function: CHANGE_SPEAKER_FUNCTION, args: { utterance_id: "u-1" } } },
    ]);
  });

  it("says the automatic speaker returns once the chapter is saved", () => {
    expect(pendingSpeakerNoteObjects({ kind: "automatic" }, "u-1")[0]).toEqual({ text: "Automatic speaker after the chapter is saved" });
  });
});

describe("caret notes", () => {
  it("shows a note in an empty strip and clears it", () => {
    const layout = new AppLayout({});

    layout.showCaretNote([{ text: "Spoken by Mary" }]);
    expect(strip(layout).hidden).toBe(false);
    expect(strip(layout).textContent).toContain("Spoken by Mary");

    layout.clearCaretNote();
    expect(strip(layout).hidden).toBe(true);
  });

  it("replaces an earlier caret note", () => {
    const layout = new AppLayout({});

    layout.showCaretNote([{ text: "Spoken by Mary" }]);
    layout.showCaretNote([{ text: "Spoken by John" }]);

    expect(strip(layout).textContent).toContain("Spoken by John");
    expect(strip(layout).textContent).not.toContain("Mary");
  });

  it("never replaces a reply or notice already in the strip, and never clears one", () => {
    const layout = new AppLayout({});
    layout.showResponse([{ text: "The chapter has 11 unsaved changes" }]);

    layout.showCaretNote([{ text: "Spoken by Mary" }]);
    expect(strip(layout).textContent).toContain("unsaved changes");
    expect(strip(layout).textContent).not.toContain("Mary");

    layout.clearCaretNote();
    expect(strip(layout).textContent).toContain("unsaved changes");
  });

  it("is displaced by a reply, and clearing it then leaves the reply", () => {
    const layout = new AppLayout({});
    layout.showCaretNote([{ text: "Spoken by Mary" }]);

    layout.showResponse([{ text: "A reply" }]);
    layout.clearCaretNote();

    expect(strip(layout).textContent).toContain("A reply");
  });

  it("can show again once the strip is cleared", () => {
    const layout = new AppLayout({});
    layout.showResponse([{ text: "A reply" }]);
    layout.cancelResponse();

    layout.showCaretNote([{ text: "Spoken by Mary" }]);

    expect(strip(layout).textContent).toContain("Spoken by Mary");
  });
});
