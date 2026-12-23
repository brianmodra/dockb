import type { ExportTemplate, TemplateSettings, TextStyleSettings } from "../src/renderer/api/exportTypes";

function style(overrides: Partial<TextStyleSettings> = {}): TextStyleSettings {
  return {
    font: "Times New Roman",
    size_pt: 12,
    bold: false,
    italic: false,
    underline: false,
    alignment: "left",
    first_line_indent_mm: 12.7,
    left_indent_mm: 0,
    right_indent_mm: 0,
    space_before_pt: 0,
    space_after_pt: 0,
    ...overrides,
  };
}

export function standardSettings(): TemplateSettings {
  return {
    line_spacing: { kind: "multiple", value: 2 },
    page: {
      paper: "a4",
      custom_width_mm: 210,
      custom_height_mm: 297,
      margin_top_mm: 25.4,
      margin_bottom_mm: 25.4,
      margin_left_mm: 25.4,
      margin_right_mm: 25.4,
      chapter_on_new_page: true,
    },
    body: style(),
    first_paragraph: style(),
    reading_quote: style({ first_line_indent_mm: 0, left_indent_mm: 12.7, right_indent_mm: 12.7 }),
    writing_quote: style({ first_line_indent_mm: 0, left_indent_mm: 12.7, right_indent_mm: 12.7 }),
    chapter_heading_style: style({ alignment: "center", space_before_pt: 72, space_after_pt: 24 }),
    scene_break_style: style({ alignment: "center" }),
    drop_cap: { position: "none", height_lines: 3, font: null, gap_mm: 0 },
    chapter_heading: { label: "Chapter", number: "words", name_shown: false, name_position: "same_line", capitals: "as_written" },
    text: { dialogue_quotes: "as_typed", scene_break_marker: "#", keep_monospace: false, keep_sizes: false, monospace_font: "Courier New" },
    title_page: { enabled: true, contact_details: true, word_count: "nearest_1000" },
    running_header: { enabled: true, position: "top", alignment: "right", text: "{name} / {TITLE} / {page}" },
  };
}

export const STANDARD: ExportTemplate = { id: "standard", name: "Standard manuscript", read_only: true, settings: standardSettings() };
export const PENGUIN: ExportTemplate = { id: "t1", name: "Penguin", read_only: false, settings: standardSettings() };

export function byTestId<T extends HTMLElement = HTMLElement>(testid: string): T {
  const found = Array.from(document.querySelectorAll<T>(`[data-testid="${testid}"]`)).pop();
  if (found === undefined) {
    throw new Error(`nothing has the test id ${testid}`);
  }
  return found;
}

export function type(testid: string, value: string): void {
  const input = byTestId<HTMLInputElement>(testid);
  input.value = value;
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

export function choose(testid: string, value: string): void {
  const select = byTestId<HTMLSelectElement>(testid);
  select.value = value;
  select.dispatchEvent(new Event("change", { bubbles: true }));
}
