import { afterEach, describe, expect, it, vi } from "vitest";

import { openTemplatesDialog } from "../src/renderer/layout/templatesDialog";
import { PENGUIN, STANDARD, byTestId, type } from "./export-fixtures";

afterEach(() => document.body.replaceChildren());

async function open() {
  const api = {
    listExportTemplates: vi.fn(async () => ({ templates: [STANDARD, PENGUIN], last_used_id: null })),
    createExportTemplate: vi.fn(async () => PENGUIN),
    updateExportTemplate: vi.fn(async () => PENGUIN),
    deleteExportTemplate: vi.fn(async () => undefined),
  };
  const closed = openTemplatesDialog({ api, buildPreview: null });
  await vi.waitFor(() => expect(rows()).toHaveLength(2));
  return { api, closed };
}

const rows = (): HTMLElement[] => Array.from(document.querySelectorAll<HTMLElement>("[data-testid='template-row']"));
const buttonsOf = (row: HTMLElement): string[] => Array.from(row.querySelectorAll("button"), (button) => button.textContent ?? "");
const click = (row: HTMLElement, testid: string): void => row.querySelector<HTMLElement>(`[data-testid='${testid}']`)!.click();
const confirm = (label: string): void =>
  Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")).find((button) => button.textContent === label)!.click();

describe("export templates dialog", () => {
  it("lists the templates, and lets the built-in one only be copied", async () => {
    await open();
    expect(rows().map((row) => row.querySelector(".template-row-name")?.textContent)).toEqual(["Standard manuscript", "Penguin"]);
    expect(rows().map(buttonsOf)).toEqual([["Copy…"], ["Edit…", "Copy…", "Delete"]]);
  });

  it("makes a new template from the built-in one", async () => {
    const { api } = await open();
    byTestId("templates-new").click();
    type("template-name", "Mine");
    byTestId("template-save").click();
    await vi.waitFor(() => expect(api.listExportTemplates).toHaveBeenCalledTimes(2));
    expect(api.createExportTemplate).toHaveBeenCalledWith("Mine", STANDARD.settings);
  });

  it("copies a template under another name", async () => {
    const { api } = await open();
    click(rows()[1], "template-copy");
    expect(byTestId<HTMLInputElement>("template-name").value).toBe("Penguin copy");
    byTestId("template-save").click();
    await vi.waitFor(() => expect(api.createExportTemplate).toHaveBeenCalledWith("Penguin copy", PENGUIN.settings));
  });

  it("changes a template", async () => {
    const { api } = await open();
    click(rows()[1], "template-edit");
    type("template-body-size_pt", "10");
    byTestId("template-save").click();
    await vi.waitFor(() => expect(api.listExportTemplates).toHaveBeenCalledTimes(2));
    expect(api.updateExportTemplate).toHaveBeenCalledWith(
      "t1",
      "Penguin",
      expect.objectContaining({ body: expect.objectContaining({ size_pt: 10 }) }),
    );
  });

  it("deletes a template only once the writer confirms", async () => {
    const { api } = await open();
    click(rows()[1], "template-delete");
    confirm("Cancel");
    await Promise.resolve();
    expect(api.deleteExportTemplate).not.toHaveBeenCalled();
    click(rows()[1], "template-delete");
    confirm("Delete");
    await vi.waitFor(() => expect(api.deleteExportTemplate).toHaveBeenCalledWith("t1"));
  });

  it("says when the templates cannot be loaded or deleted", async () => {
    const { api } = await open();
    api.deleteExportTemplate.mockRejectedValue(new Error("no connection"));
    click(rows()[1], "template-delete");
    confirm("Delete");
    await vi.waitFor(() => expect(byTestId("templates-problem").textContent).toBe("Could not delete the template: no connection"));
  });

  it("resolves once it is closed", async () => {
    const { closed } = await open();
    byTestId("templates-close").click();
    await closed;
    expect(document.querySelector("[data-testid='modal']")).toBeNull();
  });
});
