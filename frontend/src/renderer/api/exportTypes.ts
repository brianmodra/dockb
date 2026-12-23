/** What the export routes send and receive; the settings are described in README_export.md. */

export type TextAlignment = "left" | "center" | "right" | "justify";

export interface TextStyleSettings {
  font: string;
  size_pt: number;
  bold: boolean;
  italic: boolean;
  underline: boolean;
  alignment: TextAlignment;
  first_line_indent_mm: number;
  left_indent_mm: number;
  right_indent_mm: number;
  space_before_pt: number;
  space_after_pt: number;
}

export interface TemplateSettings {
  /** For every kind of paragraph. */
  line_spacing: { kind: "multiple" | "exact"; value: number };
  page: {
    paper: "a4" | "us_letter" | "custom";
    custom_width_mm: number;
    custom_height_mm: number;
    margin_top_mm: number;
    margin_bottom_mm: number;
    margin_left_mm: number;
    margin_right_mm: number;
    chapter_on_new_page: boolean;
  };
  body: TextStyleSettings;
  first_paragraph: TextStyleSettings;
  reading_quote: TextStyleSettings;
  writing_quote: TextStyleSettings;
  chapter_heading_style: TextStyleSettings;
  scene_break_style: TextStyleSettings;
  drop_cap: { position: "none" | "paragraph" | "margin"; height_lines: number; font: string | null; gap_mm: number };
  chapter_heading: {
    label: string;
    number: "digits" | "words" | "none";
    name_shown: boolean;
    name_position: "same_line" | "next_line";
    capitals: "as_written" | "all";
  };
  text: {
    dialogue_quotes: "as_typed" | "single" | "double";
    scene_break_marker: string;
    keep_monospace: boolean;
    keep_sizes: boolean;
    monospace_font: string;
  };
  title_page: { enabled: boolean; contact_details: boolean; word_count: "none" | "nearest_100" | "nearest_1000" | "exact" };
  running_header: { enabled: boolean; position: "top" | "bottom"; alignment: "left" | "center" | "right"; text: string };
}

export interface ExportTemplate {
  id: string;
  name: string;
  /** True only for the template DockB supplies, which can be copied but not changed. */
  read_only: boolean;
  settings: TemplateSettings;
}

export interface ExportTemplatesResponse {
  templates: ExportTemplate[];
  /** Null unless the request named a document. */
  last_used_id: string | null;
}

export interface ContactDetails {
  legal_name: string;
  address: string;
  email: string;
  phone: string;
}

export interface ExportHeading {
  chapter_id: string;
  lines: string[];
}

export interface ExportRequest {
  template_id: string;
  format: "docx";
  /** Null for the whole document. */
  chapter_ids: string[] | null;
}
