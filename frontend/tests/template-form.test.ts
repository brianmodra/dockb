import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { TemplateSettings } from "../src/renderer/api/exportTypes";
import { ApiError } from "../src/renderer/api/http";
import { openTemplateForm } from "../src/renderer/layout/templateForm";
import type { BuildTemplatePreview } from "../src/renderer/layout/templatePreview";
import { TEMPLATE_FIELD_GROUPS } from "../src/renderer/layout/templateFields";
import { byTestId, choose, standardSettings, type } from "./export-fixtures";

const save = vi.fn<(name: string, settings: TemplateSettings) => Promise<void>>();

const buildPreview = vi.fn<BuildTemplatePreview>();

function open(settings = standardSettings(), name = "Penguin"): Promise<boolean> {
  return openTemplateForm({ title: "Edit template", name, settings, save, buildPreview });
}

async function saved(): Promise<TemplateSettings> {
  byTestId("template-save").click();
  await vi.waitFor(() => expect(save).toHaveBeenCalled());
  return save.mock.calls[0][1];
}

beforeEach(() => {
  save.mockReset();
  save.mockResolvedValue(undefined);
  window.localStorage.clear();
});

afterEach(() => document.body.replaceChildren());

function leafPaths(value: unknown, path: string[] = []): string[] {
  return typeof value === "object" && value !== null
    ? Object.entries(value).flatMap(([key, child]) => leafPaths(child, [...path, key]))
    : [path.join(".")];
}

describe("template form", () => {
  it("has a field for every setting", () => {
    const shown = TEMPLATE_FIELD_GROUPS.flatMap((group) => group.fields.map((field) => field.path.join(".")));
    expect(shown.sort()).toEqual(leafPaths(standardSettings()).sort());
  });

  it("saves the settings unchanged when nothing is edited, in either unit", async () => {
    const closed = open();
    choose("template-length-unit", "in");
    expect(byTestId<HTMLInputElement>("template-page-margin_left_mm").value).toBe("1");
    choose("template-length-unit", "mm");
    expect(byTestId<HTMLInputElement>("template-page-margin_left_mm").value).toBe("25.4");
    expect(await saved()).toEqual(standardSettings());
    expect(save.mock.calls[0][0]).toBe("Penguin");
    expect(await closed).toBe(true);
    expect(document.querySelector("[data-testid='modal']")).toBeNull();
  });

  it("saves what was edited and leaves the template it was given alone", async () => {
    const original = standardSettings();
    void open(original);
    type("template-name", " Puffin ");
    type("template-body-font", "Garamond");
    type("template-body-size_pt", "11.5");
    choose("template-text-dialogue_quotes", "single");
    byTestId("template-chapter_heading-name_shown").click();
    choose("template-length-unit", "in");
    type("template-page-margin_top_mm", "2");

    const settings = await saved();

    expect(save.mock.calls[0][0]).toBe("Puffin");
    expect(settings.body).toMatchObject({ font: "Garamond", size_pt: 11.5 });
    expect(settings.text.dialogue_quotes).toBe("single");
    expect(settings.chapter_heading.name_shown).toBe(true);
    expect(settings.page.margin_top_mm).toBeCloseTo(50.8);
    expect(original).toEqual(standardSettings());
  });

  it("remembers the unit for the next form", () => {
    void open();
    choose("template-length-unit", "in");
    document.body.replaceChildren();
    void open();
    expect(byTestId<HTMLSelectElement>("template-length-unit").value).toBe("in");
  });

  it("cannot be saved without a name or with a number that cannot be read", () => {
    void open();
    const button = byTestId<HTMLButtonElement>("template-save");
    type("template-name", " ");
    expect(button.disabled).toBe(true);
    type("template-name", "x");
    expect(button.disabled).toBe(false);
    type("template-body-size_pt", "");
    expect(button.disabled).toBe(true);
    type("template-body-size_pt", "12");
    type("template-drop_cap-height_lines", "2.5");
    expect(button.disabled).toBe(true);
    type("template-drop_cap-height_lines", "2");
    expect(button.disabled).toBe(false);
  });

  it("greys out settings that have no effect", () => {
    void open();
    const width = byTestId<HTMLInputElement>("template-page-custom_width_mm");
    const lines = byTestId<HTMLInputElement>("template-drop_cap-height_lines");
    expect([width.disabled, lines.disabled]).toEqual([true, true]);
    choose("template-page-paper", "custom");
    choose("template-drop_cap-position", "margin");
    expect([width.disabled, lines.disabled]).toEqual([false, false]);
    byTestId("template-title_page-enabled").click();
    expect(byTestId<HTMLSelectElement>("template-title_page-word_count").disabled).toBe(true);
  });

  it("stores an empty drop cap font as the paragraph's own", async () => {
    const settings = standardSettings();
    settings.drop_cap = { position: "paragraph", height_lines: 3, font: "Garamond", gap_mm: 0 };
    void open(settings);
    type("template-drop_cap-font", " ");
    expect((await saved()).drop_cap.font).toBeNull();
  });

  it("keeps the spacing about the same when its kind changes", async () => {
    void open();
    choose("template-body-line_spacing-kind", "exact");
    expect(byTestId<HTMLInputElement>("template-body-line_spacing-value").value).toBe("28");
    choose("template-body-line_spacing-kind", "multiple");
    expect((await saved()).body.line_spacing.value).toBeCloseTo(2, 1);
  });

  it("shows why the server refused the template and stays open", async () => {
    save.mockRejectedValue(new ApiError(409, "duplicate_template_name: Penguin"));
    void open();
    byTestId("template-save").click();
    await vi.waitFor(() => expect(byTestId("template-problem").textContent).toBe('There is already a template named "Penguin"'));
    expect(byTestId<HTMLButtonElement>("template-save").disabled).toBe(false);
  });

  it("saves nothing on Cancel", async () => {
    const closed = open();
    byTestId("template-cancel").click();
    expect(await closed).toBe(false);
    expect(save).not.toHaveBeenCalled();
  });
});
