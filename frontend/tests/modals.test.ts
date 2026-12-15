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
    });
    expect(modal()).toBeNull();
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
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18 });
    const box = modal()!.querySelector<HTMLInputElement>("[data-testid='raw-markdown-checkbox']")!;
    expect(box).not.toBeNull();
    expect(box.checked).toBe(false);
    expect(modal()!.textContent).toContain("Enable raw markdown mode");
    box.checked = true;
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    expect(Array.from(buttons).map((b) => b.textContent)).toEqual(["Cancel", "Done"]);
    buttons[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toEqual({ rawMarkdownEnabled: true, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18 });
    expect(modal()).toBeNull();
  });

  it("userSettingsModal shows when AI work runs and answers the time chosen", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18 });
    const start = modal()!.querySelector<HTMLInputElement>("[data-testid='after-hours-start']")!;
    expect(start.type).toBe("time");
    expect(start.value).toBe("22:00");
    expect(modal()!.textContent).toContain("Run AI work after");
    start.value = "20:30";
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
    expect(await promise).toEqual({ rawMarkdownEnabled: false, afterHoursStart: "20:30", editorFont: "andrea-typed", editorFontSize: 18 });
  });

  it("userSettingsModal keeps the time it started with when the box is cleared", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "21:00", editorFont: "andrea-typed", editorFontSize: 18 });
    modal()!.querySelector<HTMLInputElement>("[data-testid='after-hours-start']")!.value = "";
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
    expect(await promise).toEqual({ rawMarkdownEnabled: false, afterHoursStart: "21:00", editorFont: "andrea-typed", editorFontSize: 18 });
  });

  it("userSettingsModal offers the editor fonts and answers the one chosen", async () => {
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "victoria", editorFontSize: 18 });
    const font = modal()!.querySelector<HTMLSelectElement>("[data-testid='editor-font']")!;
    expect(font.closest("label")!.textContent).toContain("Editor font");
    expect(Array.from(font.options, (option) => option.text)).toEqual(["Courier", "Andrea Typed", "Victoria", "Splendid"]);
    expect(font.value).toBe("victoria");
    font.value = "courier";
    modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();
    expect(await promise).toEqual({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "courier", editorFontSize: 18 });
  });

  describe("userSettingsModal editor font size", () => {
    const initial = { rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "courier", editorFontSize: 17 } as const;
    const sizeBox = (): HTMLInputElement => modal()!.querySelector<HTMLInputElement>("[data-testid='editor-font-size']")!;
    const typicalSizes = (): HTMLSelectElement =>
      modal()!.querySelector<HTMLSelectElement>("[data-testid='editor-font-size-typical']")!;
    const clickDone = (): void => modal()!.querySelectorAll<HTMLElement>("[data-testid='modal-button']")[1].click();

    it("starts at the current size and answers the number typed", async () => {
      const promise = userSettingsModal(initial);
      expect(sizeBox().type).toBe("number");
      expect(sizeBox().value).toBe("17");
      expect(sizeBox().closest("label")!.textContent).toContain("Editor font size");
      sizeBox().value = "21";
      clickDone();
      expect((await promise)!.editorFontSize).toBe(21);
    });

    it("puts a typical size chosen from the pulldown in the number box", async () => {
      const promise = userSettingsModal(initial);
      expect(Array.from(typicalSizes().options, (option) => option.value)).toEqual(
        ["", "10", "12", "14", "16", "18", "20", "24", "28", "32", "36"],
      );
      typicalSizes().value = "24";
      typicalSizes().dispatchEvent(new Event("change", { bubbles: true }));
      expect(sizeBox().value).toBe("24");
      clickDone();
      expect((await promise)!.editorFontSize).toBe(24);
    });

    it("shows the typed size in the pulldown only when it is a typical one", async () => {
      const promise = userSettingsModal(initial);
      expect(typicalSizes().value).toBe("");
      sizeBox().value = "18";
      sizeBox().dispatchEvent(new Event("input", { bubbles: true }));
      expect(typicalSizes().value).toBe("18");
      sizeBox().value = "19";
      sizeBox().dispatchEvent(new Event("input", { bubbles: true }));
      expect(typicalSizes().value).toBe("");
      clickDone();
      await promise;
    });

    it.each([
      ["", 17],
      ["2", 8],
      ["500", 72],
      ["18.6", 19],
    ])("answers a whole size in range when the box holds '%s'", async (typed, expected) => {
      const promise = userSettingsModal(initial);
      sizeBox().value = typed;
      clickDone();
      expect((await promise)!.editorFontSize).toBe(expected);
    });
  });

  it("userSettingsModal offers to remove two-factor once it is known to be on", async () => {
    const onRemoveTwoFactor = vi.fn(async () => true);
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18 }, { twoFactorMethod: Promise.resolve("totp"), onRemoveTwoFactor });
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
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18 }, {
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
    const promise = userSettingsModal({ rawMarkdownEnabled: false, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18 }, {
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
    const promise = userSettingsModal({ rawMarkdownEnabled: true, afterHoursStart: "22:00", editorFont: "andrea-typed", editorFontSize: 18 });
    const box = modal()!.querySelector<HTMLInputElement>("[data-testid='raw-markdown-checkbox']")!;
    expect(box.checked).toBe(true);
    const buttons = modal()!.querySelectorAll("[data-testid='modal-button']");
    buttons[0].dispatchEvent(new MouseEvent("click", { bubbles: true }));
    expect(await promise).toBeNull();
  });
});