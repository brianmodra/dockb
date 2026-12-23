/** Which settings the template form shows, how they are grouped, and what each is called. */

import type { TemplateSettings, TextStyleSettings } from "../api/exportTypes";

type Choice = readonly [value: string, label: string];

interface FieldBase {
  /** Where the value lives in the template's settings. */
  path: readonly string[];
  label: string;
  /** The field is greyed out while this answers false. */
  usedWhen?: (settings: TemplateSettings) => boolean;
}

export type TemplateField = FieldBase &
  (
    | { kind: "checkbox" }
    | { kind: "text" }
    | { kind: "font"; emptyMeans?: string }
    | { kind: "select"; choices: readonly Choice[] }
    /** A plain number, such as a size in points. */
    | { kind: "number"; whole?: boolean }
    /** A length stored in millimetres and shown in the writer's unit. */
    | { kind: "length" }
  );

export interface TemplateFieldGroup {
  key: string;
  title: string;
  note?: string;
  fields: TemplateField[];
}

export const SUGGESTED_FONTS = [
  "Times New Roman",
  "Courier New",
  "Garamond",
  "Georgia",
  "Baskerville Old Face",
  "Book Antiqua",
  "Palatino Linotype",
  "Cambria",
  "Calibri",
  "Arial",
];

type StyleKey = {
  [Key in keyof TemplateSettings]: TemplateSettings[Key] extends TextStyleSettings ? Key : never;
}[keyof TemplateSettings];

const ALIGNMENTS: readonly Choice[] = [
  ["left", "Left"],
  ["center", "Centre"],
  ["right", "Right"],
];

function styleGroup(key: StyleKey, title: string, note?: string): TemplateFieldGroup {
  return {
    key,
    title,
    note,
    fields: [
      { path: [key, "font"], label: "Font", kind: "font" },
      { path: [key, "size_pt"], label: "Size (points)", kind: "number" },
      { path: [key, "bold"], label: "Bold", kind: "checkbox" },
      { path: [key, "italic"], label: "Italic", kind: "checkbox" },
      { path: [key, "underline"], label: "Underline", kind: "checkbox" },
      { path: [key, "alignment"], label: "Alignment", kind: "select", choices: [...ALIGNMENTS, ["justify", "Justified"]] },
      { path: [key, "first_line_indent_mm"], label: "First-line indent", kind: "length" },
      { path: [key, "left_indent_mm"], label: "Left indent", kind: "length" },
      { path: [key, "right_indent_mm"], label: "Right indent", kind: "length" },
      { path: [key, "space_before_pt"], label: "Space before (points)", kind: "number" },
      { path: [key, "space_after_pt"], label: "Space after (points)", kind: "number" },
    ],
  };
}

const isCustomPaper = (settings: TemplateSettings): boolean => settings.page.paper === "custom";
const hasDropCap = (settings: TemplateSettings): boolean => settings.drop_cap.position !== "none";
const hasTitlePage = (settings: TemplateSettings): boolean => settings.title_page.enabled;
const hasRunningHeader = (settings: TemplateSettings): boolean => settings.running_header.enabled;

export const TEMPLATE_FIELD_GROUPS: TemplateFieldGroup[] = [
  {
    key: "general",
    title: "General",
    fields: [
      {
        path: ["line_spacing", "kind"],
        label: "Line spacing",
        kind: "select",
        choices: [
          ["multiple", "Multiple of single spacing"],
          ["exact", "Exact points"],
        ],
      },
      { path: ["line_spacing", "value"], label: "Line spacing amount", kind: "number" },
    ],
  },
  {
    key: "page",
    title: "Page",
    fields: [
      {
        path: ["page", "paper"],
        label: "Paper",
        kind: "select",
        choices: [
          ["a4", "A4"],
          ["us_letter", "US Letter"],
          ["custom", "Custom"],
        ],
      },
      { path: ["page", "custom_width_mm"], label: "Paper width", kind: "length", usedWhen: isCustomPaper },
      { path: ["page", "custom_height_mm"], label: "Paper height", kind: "length", usedWhen: isCustomPaper },
      { path: ["page", "margin_top_mm"], label: "Top margin", kind: "length" },
      { path: ["page", "margin_bottom_mm"], label: "Bottom margin", kind: "length" },
      { path: ["page", "margin_left_mm"], label: "Left margin", kind: "length" },
      { path: ["page", "margin_right_mm"], label: "Right margin", kind: "length" },
      { path: ["page", "chapter_on_new_page"], label: "Start each chapter on a new page", kind: "checkbox" },
    ],
  },
  styleGroup("body", "Body text"),
  styleGroup("first_paragraph", "First paragraph", "The paragraph after a chapter heading or a scene break."),
  styleGroup("reading_quote", "Quote, reading"),
  styleGroup("writing_quote", "Quote, writing"),
  styleGroup("chapter_heading_style", "Chapter heading style"),
  styleGroup("scene_break_style", "Scene break style"),
  {
    key: "drop_cap",
    title: "Drop cap",
    note: "A large first letter at the start of each chapter. It suits finished pages better than submissions.",
    fields: [
      {
        path: ["drop_cap", "position"],
        label: "Position",
        kind: "select",
        choices: [
          ["none", "None"],
          ["paragraph", "In the paragraph"],
          ["margin", "In the margin"],
        ],
      },
      { path: ["drop_cap", "height_lines"], label: "Height (lines, 2 to 10)", kind: "number", whole: true, usedWhen: hasDropCap },
      { path: ["drop_cap", "font"], label: "Font", kind: "font", emptyMeans: "The paragraph's font", usedWhen: hasDropCap },
      { path: ["drop_cap", "gap_mm"], label: "Gap to the text", kind: "length", usedWhen: hasDropCap },
    ],
  },
  {
    key: "chapter_heading",
    title: "Chapter headings",
    fields: [
      { path: ["chapter_heading", "label"], label: "Label", kind: "text" },
      {
        path: ["chapter_heading", "number"],
        label: "Number",
        kind: "select",
        choices: [
          ["words", "Words"],
          ["digits", "Digits"],
          ["none", "None"],
        ],
      },
      { path: ["chapter_heading", "name_shown"], label: "Show the chapter's name", kind: "checkbox" },
      {
        path: ["chapter_heading", "name_position"],
        label: "Name position",
        kind: "select",
        choices: [
          ["same_line", "On the same line"],
          ["next_line", "On the next line"],
        ],
        usedWhen: (settings) => settings.chapter_heading.name_shown,
      },
      {
        path: ["chapter_heading", "capitals"],
        label: "Capitals",
        kind: "select",
        choices: [
          ["as_written", "As written"],
          ["all", "All capitals"],
        ],
      },
    ],
  },
  {
    key: "text",
    title: "Text",
    fields: [
      {
        path: ["text", "dialogue_quotes"],
        label: "Dialogue quotes",
        kind: "select",
        choices: [
          ["as_typed", "As typed"],
          ["double", "Double"],
          ["single", "Single"],
        ],
      },
      { path: ["text", "scene_break_marker"], label: "Scene break marker (empty for a blank line)", kind: "text" },
      { path: ["text", "keep_sizes"], label: "Keep text sizes", kind: "checkbox" },
      { path: ["text", "keep_monospace"], label: "Keep monospace text", kind: "checkbox" },
      {
        path: ["text", "monospace_font"],
        label: "Monospace font",
        kind: "font",
        usedWhen: (settings) => settings.text.keep_monospace,
      },
    ],
  },
  {
    key: "title_page",
    title: "Title page",
    note: "Only an export of the whole document has a title page.",
    fields: [
      { path: ["title_page", "enabled"], label: "Include a title page", kind: "checkbox" },
      { path: ["title_page", "contact_details"], label: "Show contact details", kind: "checkbox", usedWhen: hasTitlePage },
      {
        path: ["title_page", "word_count"],
        label: "Word count",
        kind: "select",
        choices: [
          ["none", "Not shown"],
          ["nearest_100", "To the nearest 100"],
          ["nearest_1000", "To the nearest 1,000"],
          ["exact", "Exact"],
        ],
        usedWhen: hasTitlePage,
      },
    ],
  },
  {
    key: "running_header",
    title: "Running header",
    note: "The text may use {name}, {title}, {TITLE} for capitals, and {page}.",
    fields: [
      { path: ["running_header", "enabled"], label: "Include a running header", kind: "checkbox" },
      {
        path: ["running_header", "position"],
        label: "Position",
        kind: "select",
        choices: [
          ["top", "Top of the page"],
          ["bottom", "Bottom of the page"],
        ],
        usedWhen: hasRunningHeader,
      },
      { path: ["running_header", "alignment"], label: "Alignment", kind: "select", choices: ALIGNMENTS, usedWhen: hasRunningHeader },
      { path: ["running_header", "text"], label: "Text", kind: "text", usedWhen: hasRunningHeader },
    ],
  },
];
