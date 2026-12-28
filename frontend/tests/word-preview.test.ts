import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderAsync } from "docx-preview";

import type { TemplateSettings } from "../src/renderer/api/exportTypes";
import { ApiError } from "../src/renderer/api/http";
import { openTemplateForm } from "../src/renderer/layout/templateForm";
import type { BuildTemplatePreview } from "../src/renderer/layout/templatePreview";
import { renderWordFile } from "../src/renderer/layout/wordPreview";
import { byTestId, standardSettings, type } from "./export-fixtures";

vi.mock("docx-preview", () => ({ renderAsync: vi.fn() }));

const FILE = new Blob(["docx"]);
const header = (text = "1"): string => `<header><p><span>Berg / </span><span class="docx_pagenumber">${text}</span></p></header>`;
const page = (body: string, top = ""): string => `<section class="docx">${top}<article>${body}</article></section>`;

function rendersAs(html: string): void {
  vi.mocked(renderAsync).mockImplementation(async (_file, body, styles) => {
    body.innerHTML = html;
    styles!.innerHTML = "<style>p { color: red; }</style>";
  });
}

beforeEach(() => rendersAs(page("<p>Text</p>")));
afterEach(() => {
  document.body.replaceChildren();
  vi.mocked(renderAsync).mockReset();
});

describe("rendering a Word file", () => {
  const container = document.createElement("div");
  const pageTexts = (): string[] =>
    Array.from(container.shadowRoot!.querySelectorAll("section.docx"), (section) => section.textContent ?? "");

  it("keeps the file's styles away from the editor's", async () => {
    await renderWordFile(container, FILE, { height_lines: 3, gap_mm: 0 });
    expect(container.shadowRoot!.querySelector("style")!.textContent).toContain("color: red");
    expect(document.head.innerHTML + document.body.innerHTML).not.toContain("color: red");
  });

  it("stands the pages on a light grey, not on docx-preview's own", async () => {
    await renderWordFile(container, FILE, { height_lines: 3, gap_mm: 0 });
    const styles = Array.from(container.shadowRoot!.querySelectorAll("style"), (style) => style.textContent).join("\n");
    expect(styles).toMatch(/\.docx-wrapper \{[^}]*background: var\(--accent-stone\) !important/);
  });

  it("leaves out empty pages and numbers the rest from the first chapter", async () => {
    rendersAs(page("<p>LINCHPIN</p>") + page("", header()) + page("<p>One</p>", header()) + page("<p>Two</p>", header()));
    await renderWordFile(container, FILE, { height_lines: 3, gap_mm: 0 });
    expect(pageTexts()).toEqual(["LINCHPIN", "Berg / 1One", "Berg / 2Two"]);
  });

  it("passes on the gap beside a drop cap", async () => {
    await renderWordFile(container, FILE, { height_lines: 3, gap_mm: 25.4 });
    expect(container.style.getPropertyValue("--drop-cap-gap")).toBe("72pt");
  });
});

describe("template preview", () => {
  const build = vi.fn<BuildTemplatePreview>();
  const shownText = (): string =>
    byTestId("word-preview-pages").firstElementChild?.shadowRoot?.querySelector("section")?.textContent ?? "";
  const open = (settings: TemplateSettings = standardSettings(), buildPreview: BuildTemplatePreview | null = build): void => {
    void openTemplateForm({ title: "Edit template", name: "Penguin", settings, save: async () => undefined, buildPreview });
  };

  beforeEach(() => {
    build.mockReset();
    build.mockResolvedValue(FILE);
  });

  it("shows the title page and the chapter with the form's settings as they stand", async () => {
    open();
    type("template-body-size_pt", "10");
    byTestId("template-preview").click();
    await vi.waitFor(() => expect(shownText()).toBe("Text"));
    byTestId("template-preview-tab-chapter").click();
    await vi.waitFor(() => expect(build).toHaveBeenCalledTimes(2));
    byTestId("template-preview-tab-title").click();
    await vi.waitFor(() => expect(shownText()).toBe("Text"));

    expect(build.mock.calls.map(([settings, tab]) => [settings.body.size_pt, tab])).toEqual([
      [10, "title"],
      [10, "chapter"],
    ]);
  });

  it("has no title tab when the template has no title page", async () => {
    open();
    byTestId("template-title_page-enabled").click();
    byTestId("template-preview").click();
    await vi.waitFor(() => expect(build).toHaveBeenCalledWith(expect.anything(), "chapter"));
    expect(document.querySelector("[data-testid='template-preview-tab-title']")).toBeNull();
  });

  it("says why settings were refused", async () => {
    build.mockRejectedValue(new ApiError(422, "page: the margins leave no room for text"));
    open();
    byTestId("template-preview").click();
    await vi.waitFor(() => expect(byTestId("word-preview-status").textContent).toBe("page: the margins leave no room for text"));
  });

  it("is off without a chapter to show, or while a number cannot be read", () => {
    open(standardSettings(), null);
    expect(byTestId<HTMLButtonElement>("template-preview").disabled).toBe(true);
    open();
    expect(byTestId<HTMLButtonElement>("template-preview").disabled).toBe(false);
    type("template-body-size_pt", "");
    expect(byTestId<HTMLButtonElement>("template-preview").disabled).toBe(true);
  });

  it("shows the tab chosen last, even when an earlier one finishes later", async () => {
    let finishTitle: (file: Blob) => void = () => undefined;
    build.mockImplementation((_settings, tab) =>
      tab === "title" ? new Promise((resolve) => (finishTitle = resolve)) : Promise.resolve(FILE),
    );
    open();
    byTestId("template-preview").click();
    byTestId("template-preview-tab-chapter").click();
    await vi.waitFor(() => expect(shownText()).toBe("Text"));
    rendersAs(page("<p>TITLE</p>"));
    finishTitle(FILE);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(shownText()).toBe("Text");
  });
});
