import { afterEach, describe, expect, it } from "vitest";
import { openChapterListSettings } from "../src/renderer/layout/chapterListSettings";

afterEach(() => {
  document.body.replaceChildren();
});

function checkbox(field: string): HTMLInputElement {
  return document.querySelector<HTMLInputElement>(`[data-testid="chapter-list-field-${field}"]`)!;
}

function labels(): string[] {
  return Array.from(document.querySelectorAll<HTMLElement>(".modal-field-label")).map((n) => n.textContent ?? "");
}

function press(label: string): void {
  Array.from(document.querySelectorAll<HTMLButtonElement>('[data-testid="modal-button"]'))
    .find((button) => button.textContent === label)!
    .click();
}

describe("chapter list settings dialog", () => {
  it("offers POV, Word count and Percentage, ticked as currently chosen", () => {
    void openChapterListSettings(["pov", "percentage"]);

    expect(labels()).toEqual(["POV", "Word count", "Percentage"]);
    expect(checkbox("percentage").checked).toBe(true);
    expect(checkbox("pov").checked).toBe(true);
    expect(checkbox("word_count").checked).toBe(false);
  });

  it("answers the ticked fields in display order on Done", async () => {
    const opened = openChapterListSettings(["pov"]);
    checkbox("word_count").click();

    press("Done");

    expect(await opened).toEqual(["pov", "word_count"]);
  });

  it("answers an empty list when everything is unticked", async () => {
    const opened = openChapterListSettings(["pov"]);
    checkbox("pov").click();

    press("Done");

    expect(await opened).toEqual([]);
  });

  it("answers null on Cancel", async () => {
    const opened = openChapterListSettings(["pov"]);
    checkbox("word_count").click();

    press("Cancel");

    expect(await opened).toBeNull();
  });
});
