import { afterEach, describe, expect, it, vi } from "vitest";
import { confirmCheckboxModal, confirmModal, editDocumentModal, openModal, promptModal, userSettingsModal } from "../src/renderer/layout/modals";

afterEach(() => {
  document.body.replaceChildren();
});

function modal(): HTMLElement | null {
  return document.querySelector("[data-testid='modal']");
}

describe("modals", () => {
  it("openModal resolves with the clicked button's value", async () => {
    const promise = openModal({
      title: "Go?",
      body: "Are you sure?",
      buttons: [
        { label: "Cancel", value: "cancel" },
        { label: "Delete", value: "delete", primary: true },
      ],
    });

    const el = modal()!;
    expect(el.querySelector<HTMLElement>("[data-testid='modal-title']")!.textContent).toBe("Go?");
    expect(el.querySelector<HTMLElement>("[data-testid='modal-body']")!.textContent).toBe("Are you sure?");
    const labels = Array.from(el.querySelectorAll("[data-testid='modal-button']")).map(
      (n) => (n as HTMLElement).textContent,
    );
    expect(labels).toEqual(["Cancel", "Delete"]);

    el.querySelectorAll("[data-testid='modal-button']")[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toBe("delete");
    expect(modal()).toBeNull();
  });

  it("confirmModal resolves true on confirm and removes the modal", async () => {
    const promise = confirmModal({ title: "Delete?", message: "Really delete?", confirmLabel: "Delete" });
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toBe(true);
    expect(modal()).toBeNull();
  });

  it("confirmModal resolves false on cancel", async () => {
    const promise = confirmModal({ title: "Delete?", message: "Really delete?", confirmLabel: "Delete" });
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toBe(false);
  });

  it("confirmCheckboxModal reports the confirmation and the box's state", async () => {
    const promise = confirmCheckboxModal({
      title: "Renumber",
      message: "Renumber all chapters?",
      checkboxLabel: " Start from 0",
      checkboxTestId: "renumber-start-zero",
      confirmLabel: "Renumber",
    });
    const box = modal()!.querySelector<HTMLInputElement>("[data-testid='renumber-start-zero']")!;
    expect(box).not.toBeNull();
    box.checked = true;
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toEqual({ confirmed: true, checked: true });
    expect(modal()).toBeNull();
  });

  it("confirmCheckboxModal reports an unticked box on cancel", async () => {
    const promise = confirmCheckboxModal({
      title: "Renumber",
      message: "Renumber all chapters?",
      checkboxLabel: " Start from 0",
      checkboxTestId: "renumber-start-zero",
      confirmLabel: "Renumber",
    });
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toEqual({ confirmed: false, checked: false });
  });

  it("promptModal pre-fills the input and returns typed text on confirm", async () => {
    const promise = promptModal({
      title: "Rename",
      label: "New name",
      initial: "Old Title",
      confirmLabel: "Rename",
    });
    const input = modal()!.querySelector<HTMLInputElement>("[data-testid='modal-input']")!;
    expect(input.value).toBe("Old Title");
    input.value = "New Title";
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));

    const result = await promise;
    expect(result.value).toBe("confirm");
    expect(result.input).toBe("New Title");
  });

  it("promptModal returns null on cancel with the untouched input", async () => {
    const promise = promptModal({ title: "Rename", label: "New name", initial: "Old", confirmLabel: "Rename" });
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    const result = await promise;
    expect(result.value).toBe(null);
    expect(result.input).toBe("Old");
  });

  it("editDocumentModal pre-fills title, author and perspective and saves the new values", async () => {
    const promise = editDocumentModal({
      title: "Faith",
      author: "Paul",
      narrative_perspective: "first_person",
      perspectives: [
        { code: "first_person", label: "First Person" },
        { code: "epistolary", label: "Epistolary" },
      ],
    });
    const titleInput = modal()!.querySelector<HTMLInputElement>("[data-testid='modal-input-title']")!;
    const authorInput = modal()!.querySelector<HTMLInputElement>("[data-testid='modal-input-author']")!;
    const perspective = modal()!.querySelector<HTMLSelectElement>(
      "[data-testid='modal-select-narrative-perspective']",
    )!;
    expect(titleInput.value).toBe("Faith");
    expect(authorInput.value).toBe("Paul");
    expect(perspective.value).toBe("first_person");
    const labels = Array.from(
      perspective.querySelectorAll<HTMLOptionElement>("[data-testid='modal-option-narrative-perspective']"),
    ).map((option) => option.textContent);
    expect(labels).toEqual(["None", "First Person", "Epistolary"]);

    titleInput.value = "Hope";
    authorInput.value = "Brian";
    perspective.value = "epistolary";
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));

    expect(await promise).toEqual({
      title: "Hope",
      author: "Brian",
      narrative_perspective: "epistolary",
      nightly_attribution: false,
      nightly_pov_analysis: false,
      nightly_passage_index: false,
      nightly_voice_analysis: false,
      pov_suggestions: false,
      dialogue_quotes: "double",
      header_name: "",
    });
    expect(modal()).toBeNull();
  });

  it.each([
    ["nightly_attribution", "nightly-attribution-checkbox", "Identify characters and speakers with AI in saved chapters every night"],
    ["nightly_pov_analysis", "nightly-pov-checkbox", "Analyse the point of view of saved chapters every night"],
    ["nightly_passage_index", "nightly-passages-checkbox", "Index the book every night so that the assistant can find passages by meaning"],
    [
      "nightly_voice_analysis",
      "nightly-voices-checkbox",
      "Analyse new and changed dialogue every night, for characters whose voice was analysed before",
    ],
    ["pov_suggestions", "pov-suggestions-checkbox", "Allow the LLM to reply with suggestions"],
  ] as const)("editDocumentModal offers %s, off unless it was chosen", async (setting, testid, label) => {
    const checkbox = (): HTMLInputElement => modal()!.querySelector<HTMLInputElement>(`[data-testid='${testid}']`)!;
    const save = (): void => modal()!.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']")[1].click();

    const first = editDocumentModal({ title: "Faith", author: "Paul" });
    expect(checkbox().checked).toBe(false);
    expect(checkbox().parentElement!.textContent).toBe(label);
    checkbox().checked = true;
    save();
    const chosen = await first;
    const settings = ["nightly_attribution", "nightly_pov_analysis", "nightly_passage_index", "nightly_voice_analysis", "pov_suggestions"] as const;
    expect(settings.filter((name) => chosen?.[name])).toEqual([setting]);

    const second = editDocumentModal({ title: "Faith", author: "Paul", [setting]: true });
    expect(checkbox().checked).toBe(true);
    save();
    expect((await second)?.[setting]).toBe(true);
  });

  describe("editDocumentModal dialogue quotes", () => {
    const quotes = (): HTMLSelectElement => document.querySelector<HTMLSelectElement>("[data-testid='document-dialogue-quotes']")!;
    const click = (label: string): void =>
      Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")).findLast((button) => button.textContent === label)!.click();
    const settle = (): Promise<void> => new Promise((r) => setTimeout(r, 0));

    it("offers the kind the document uses, and saves it without asking when it is left alone", async () => {
      const promise = editDocumentModal({ title: "Faith", author: "Paul", dialogue_quotes: "single" });
      expect(quotes().closest("label")!.textContent).toContain("Dialogue uses");
      expect(Array.from(quotes().options, (option) => option.text)).toEqual(["Double quotes", "Single quotes"]);
      expect(quotes().value).toBe("single");
      click("Save");
      expect((await promise)?.dialogue_quotes).toBe("single");
    });

    it("asks before a change, and saves it once confirmed", async () => {
      const promise = editDocumentModal({ title: "Faith", author: "Paul", dialogue_quotes: "double" });
      quotes().value = "single";
      click("Save");
      expect(document.body.textContent).toContain("Speakers the AI found are lost");
      click("Change");
      expect((await promise)?.dialogue_quotes).toBe("single");
      expect(modal()).toBeNull();
    });

    it("keeps the dialog and its other edits when the change is declined", async () => {
      const promise = editDocumentModal({ title: "Faith", author: "Paul", dialogue_quotes: "double" });
      modal()!.querySelector<HTMLInputElement>("[data-testid='modal-input-title']")!.value = "Hope";
      quotes().value = "single";
      click("Save");
      click("Cancel");
      await settle();
      expect(document.querySelectorAll("[data-testid='modal']")).toHaveLength(1);
      quotes().value = "double";
      click("Save");
      expect(await promise).toMatchObject({ title: "Hope", dialogue_quotes: "double" });
    });
  });

  it("editDocumentModal resolves the None perspective as an empty code", async () => {
    const promise = editDocumentModal({
      title: "Faith",
      author: "Paul",
      narrative_perspective: "first_person",
      perspectives: [{ code: "first_person", label: "First Person" }],
    });
    const perspective = modal()!.querySelector<HTMLSelectElement>(
      "[data-testid='modal-select-narrative-perspective']",
    )!;
    perspective.value = "";
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));

    expect((await promise)?.narrative_perspective).toBe("");
  });

  it("editDocumentModal keeps Save disabled while the title is blank", async () => {
    void editDocumentModal({ title: "Faith", author: "Paul" });
    const titleInput = modal()!.querySelector<HTMLInputElement>("[data-testid='modal-input-title']")!;
    const save = modal()!.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']")[1];
    expect(save.disabled).toBe(false);
    titleInput.value = "";
    titleInput.dispatchEvent(new Event("input", { bubbles: true }));
    expect(save.disabled).toBe(true);
  });

  it("editDocumentModal resolves null on cancel", async () => {
    const promise = editDocumentModal({ title: "Faith", author: "Paul" });
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toBeNull();
  });

  it("userSettingsModal starts with the session value and answers the new one on Done", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" });
    const box = modal()!.querySelector<HTMLInputElement>("[data-testid='raw-markdown-checkbox']")!;
    expect(box).not.toBeNull();
    expect(box.checked).toBe(false);
    expect(modal()!.textContent).toContain("Enable raw markdown mode");
    box.checked = true;
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    expect(Array.from(buttons).map((b) => b.textContent)).toEqual(["Cancel", "Done"]);
    buttons[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toEqual({ rawMarkdownEnabled: true, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" });
    expect(modal()).toBeNull();
  });

  it("userSettingsModal shows when AI work runs and answers the time chosen", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" });
    const start = modal()!.querySelector<HTMLInputElement>("[data-testid='after-hours-start']")!;
    expect(start.type).toBe("time");
    expect(start.value).toBe("22:00");
    expect(modal()!.textContent).toContain("Run AI work after");
    start.value = "20:30";
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
    expect(await promise).toEqual({ rawMarkdownEnabled: false, afterHoursStart: "20:30", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" });
  });

  it("userSettingsModal keeps the time it started with when the box is cleared", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "21:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" });
    modal()!.querySelector<HTMLInputElement>("[data-testid='after-hours-start']")!.value = "";
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
    expect(await promise).toEqual({ rawMarkdownEnabled: false, afterHoursStart: "21:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" });
  });

  it("userSettingsModal offers the editor fonts and answers the one chosen", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "victoria", editorFontSize: 18, newDocumentQuotes: "double" });
    const font = modal()!.querySelector<HTMLSelectElement>("[data-testid='editor-font']")!;
    expect(font.closest("label")!.textContent).toContain("Editor font");
    expect(Array.from(font.options, (option) => option.text)).toEqual(["Courier", "Andrea Typed", "Victoria", "Splendid", "Monospace", "JMH Typewriter", "Alte Haas Grotesk", "Liberation Sans", "Latin Modern Sans"]);
    expect(font.value).toBe("victoria");
    font.value = "courier";
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
    expect(await promise).toEqual({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "courier", editorFontSize: 18, newDocumentQuotes: "double" });
  });

  describe("userSettingsModal dialogue quotes of new documents", () => {
    const settings = { rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "courier", editorFontSize: 18, newDocumentQuotes: "single" } as const;
    const quotes = (): HTMLSelectElement => modal()!.querySelector<HTMLSelectElement>("[data-testid='new-document-quotes']")!;

    it("offers double and single quotes and answers the one chosen", async () => {
      const promise = userSettingsModal(settings);
      expect(quotes().closest("label")!.textContent).toContain("New documents use");
      expect(Array.from(quotes().options, (option) => option.text)).toEqual(["Double quotes", "Single quotes"]);
      expect(quotes().value).toBe("single");
      expect(quotes().disabled).toBe(false);
      quotes().value = "double";
      modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
      expect((await promise)!.newDocumentQuotes).toBe("double");
    });

    it("cannot be changed offline", async () => {
      const promise = userSettingsModal(settings, { offline: true });
      expect(quotes().disabled).toBe(true);
      modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
      expect((await promise)!.newDocumentQuotes).toBe("single");
    });
  });

  describe("userSettingsModal editor font size", () => {
    const settingsWithSize = (editorFontSize: number) =>
      ({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "courier", editorFontSize, newDocumentQuotes: "double" }) as const;
    const sizePulldown = (): HTMLSelectElement =>
      modal()!.querySelector<HTMLSelectElement>("select[data-testid='editor-font-size']")!;
    const offeredSizes = (): string[] => Array.from(sizePulldown().options, (option) => option.value);
    const clickDone = (): void => modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();

    it("offers the typical sizes in a pulldown only, and answers the one chosen", async () => {
      const promise = userSettingsModal(settingsWithSize(18));
      expect(modal()!.querySelector("input[type='number']")).toBeNull();
      expect(offeredSizes()).toEqual(["10", "12", "14", "16", "18", "20", "24", "28", "32", "36"]);
      expect(sizePulldown().value).toBe("18");
      expect(sizePulldown().closest("label")!.textContent).toContain("Editor font size");
      sizePulldown().value = "24";
      clickDone();
      expect((await promise)!.editorFontSize).toBe(24);
    });

    it("also offers a current size that is not a typical one, in order, and keeps it when left alone", async () => {
      const promise = userSettingsModal(settingsWithSize(17));
      expect(offeredSizes()).toEqual(["10", "12", "14", "16", "17", "18", "20", "24", "28", "32", "36"]);
      expect(sizePulldown().value).toBe("17");
      clickDone();
      expect((await promise)!.editorFontSize).toBe(17);
    });
  });

  it("userSettingsModal offers to remove two-factor once it is known to be on", async () => {
    const onRemoveTwoFactor = vi.fn(async () => true);
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" }, { twoFactorMethod: Promise.resolve("totp"), onRemoveTwoFactor });
    await Promise.resolve();
    await Promise.resolve();

    const remove = modal()!.querySelector<HTMLButtonElement>("[data-testid='remove-two-factor']")!;
    expect(remove.textContent).toBe("Remove two-factor authentication");
    remove.click();
    await Promise.resolve();
    await Promise.resolve();

    expect(onRemoveTwoFactor).toHaveBeenCalledWith("totp");
    expect(modal()!.querySelector("[data-testid='remove-two-factor']")).toBeNull();
    expect(modal()!.querySelector("[data-testid='two-factor-off']")?.textContent).toBe(
      "Two-factor authentication is off.",
    );
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[0].click();
    expect(await promise).toBeNull();
  });

  it("userSettingsModal keeps the remove button when the removal is cancelled", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" }, {
      twoFactorMethod: Promise.resolve("email"),
      onRemoveTwoFactor: async () => false,
    });
    await Promise.resolve();
    await Promise.resolve();
    modal()!.querySelector<HTMLButtonElement>("[data-testid='remove-two-factor']")!.click();
    await Promise.resolve();
    await Promise.resolve();

    expect(modal()!.querySelector("[data-testid='remove-two-factor']")).not.toBeNull();
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[0].click();
    await promise;
  });

  it("userSettingsModal shows no remove button without two-factor", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" }, {
      twoFactorMethod: Promise.resolve(null),
      onRemoveTwoFactor: async () => true,
    });
    await Promise.resolve();
    await Promise.resolve();

    expect(modal()!.querySelector("[data-testid='remove-two-factor']")).toBeNull();
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[0].click();
    await promise;
  });

  it("userSettingsModal returns null on cancel and starts checked when it was enabled", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: true, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18, newDocumentQuotes: "double" });
    const box = modal()!.querySelector<HTMLInputElement>("[data-testid='raw-markdown-checkbox']")!;
    expect(box.checked).toBe(true);
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toBeNull();
  });
});