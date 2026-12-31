import { EditorState, Plugin, PluginKey, Selection, TextSelection, type Command, type Transaction } from "prosemirror-state";
import { EditorView, Decoration, DecorationSet } from "prosemirror-view";
import { Schema, type Node } from "prosemirror-model";
import { baseKeymap, splitBlock } from "prosemirror-commands";
import { keymap } from "prosemirror-keymap";
import { history, redo, undo } from "prosemirror-history";
import MarkdownIt from "markdown-it";
import type { PovProblem, ProofreadingDiagnostic } from "../api/types";
import type { TextPoint } from "../state/chapterViewStore";
import type { CaretPlace } from "./modeSwitchCaret";
import { characterMarkRanges, characterTextRanges, type SearchQuery } from "./characterSearch";
import { povProblemText } from "./povProblemText";
import type { WordNotesFor } from "./wordNotes";
import { mergedRanges, type WordRange, wordRanges } from "./wordMatch";

const insertHardBreak: Command = (state, dispatch) => {
  const br = state.schema.nodes.hardBreak;
  if (!br) {
    return false;
  }
  if (dispatch) {
    dispatch(state.tr.replaceSelectionWith(br.create()));
  }
  return true;
};

export type LayoutKind = "normal" | "quoted";
export type LayoutVariant = "" | "reading" | "writing";

export interface ParagraphLayout {
  kind: LayoutKind;
  variant: LayoutVariant;
}

export const NORMAL_LAYOUT: ParagraphLayout = { kind: "normal", variant: "" };

export type FormatStyle = "" | "italic" | "normal";
export type FormatWeight = "" | "bold" | "normal";
export type FormatFamily = "" | "monospace" | "normal";
export type FormatDecoration = "" | "underline" | "none";

export interface FormatAttrs {
  style: FormatStyle;
  weight: FormatWeight;
  family: FormatFamily;
  decoration: FormatDecoration;
  size: string;
}

export type FormatPatch = Partial<FormatAttrs>;

/** The formats a button or Ctrl key turns on and off. */
export type FormatToggle = "italic" | "bold" | "underline";

const TOGGLE_ON: Readonly<Record<FormatToggle, FormatPatch>> = {
  italic: { style: "italic" },
  bold: { weight: "bold" },
  underline: { decoration: "underline" },
};

const TOGGLE_OFF: Readonly<Record<FormatToggle, FormatPatch>> = {
  italic: { style: "" },
  bold: { weight: "" },
  underline: { decoration: "" },
};

export function isFormatToggle(value: unknown): value is FormatToggle {
  return value === "italic" || value === "bold" || value === "underline";
}

function hasToggle(attrs: FormatAttrs, toggle: FormatToggle): boolean {
  const [key, value] = Object.entries(TOGGLE_ON[toggle])[0] as [keyof FormatAttrs, string];
  return attrs[key] === value;
}

export const UNSET_FORMAT: FormatAttrs = { style: "", weight: "", family: "", size: "", decoration: "" };

/** Whether *value* is a layout the model would accept: quoted needs a variant. */
export function isParagraphLayout(value: unknown): value is ParagraphLayout {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const layout = value as Record<string, unknown>;
  if (layout.kind === "normal") {
    return layout.variant === "";
  }
  return layout.kind === "quoted" && (layout.variant === "reading" || layout.variant === "writing");
}

const schema = new Schema({
  nodes: {
    doc: { content: "(paragraph | sceneBreak)+" },
    // A scene break is not text: the writer selects and deletes it whole, and it keeps the id the chapter file gave it.
    sceneBreak: {
      atom: true,
      selectable: true,
      attrs: {
        blanksBefore: { default: 0 },
        sceneId: { default: null },
      },
      toDOM: () => ["div", { class: "scene-break", contenteditable: "false" }],
    },
    paragraph: {
      content: "inline*",
      attrs: {
        blanksBefore: { default: 0 },
        id: { default: null },
        layoutKind: { default: "normal" },
        layoutVariant: { default: "" },
        speakers: { default: [] },
      },
      toDOM: (node) =>
        node.attrs.layoutKind === "quoted"
          ? [
              "p",
              {
                class: "quoted",
                "data-layout-kind": node.attrs.layoutKind,
                "data-layout-variant": node.attrs.layoutVariant,
              },
              0,
            ]
          : ["p", 0],
    },
    text: { group: "inline" },
    hardBreak: { inline: true, group: "inline", selectable: false, toDOM: () => ["br"] },
  },
  marks: {
    sentenceBreak: { toDOM: () => ["span", { class: "wysiwyg-sb" }] },
    format: {
      attrs: {
        style: { default: "" },
        weight: { default: "" },
        family: { default: "" },
        size: { default: "" },
        decoration: { default: "" },
      },
      toDOM: (mark) => ["span", { style: displayedFormatCss(mark.attrs as FormatAttrs) }],
    },
    // A character's name, or a pronoun that means them, read from the backend's write-only
    // `<span character="Title">`. It is never serialized, and typing at its
    // edge does not extend it.
    characterName: {
      attrs: { title: { default: "" } },
      inclusive: false,
      toDOM: (mark) => ["span", { "data-character": String(mark.attrs.title) }],
    },
    // A quote's speaker, read from the backend's write-only
    // `<span speaker="Title" utterance="ID">`. It is never serialized, and
    // typing at its edge does not extend it.
    speaker: {
      attrs: { title: { default: "" }, utterance: { default: "" } },
      inclusive: false,
      toDOM: (mark) => ["span", { "data-speaker": String(mark.attrs.title) }],
    },
  },
});

const SENTENCE_BREAK = "sentenceBreak";
const FORMAT = "format";
const CHARACTER_NAME = "characterName";
const SPEAKER = "speaker";

/** The speaker mark the caret sits in: its speaker's title, empty when unknown, and its utterance. */
export interface CaretSpeaker {
  title: string;
  utteranceId: string;
}

const FRONT_MATTER_RE = /^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/;
const SPAN_TAG_RE = /<\/?span(\s[^>]*)?>/g;
const PURE_SPAN_LINE_RE = /^\s*<\/?span(\s[^>]*)?>\s*$/;
// The rules a writer types for a scene break: three or more of one of the characters, spaces allowed between them.
const TYPED_RULE_RE = /^(?:-[ \t]*){3,}$|^(?:\*[ \t]*){3,}$|^(?:_[ \t]*){3,}$/;
const RULE_TAG_RE = /^<hr\b([^>]*)>$/i;
const SHOWN_SCENE_BREAK = "* * *";

/** The scene break *line* stands for, with the id it carries, or null when the line is text. */
export function sceneBreakLine(line: string): { sceneId: string | null } | null {
  const trimmed = line.trim();
  if (TYPED_RULE_RE.test(trimmed)) {
    return { sceneId: null };
  }
  const tag = trimmed.match(RULE_TAG_RE);
  if (!tag) {
    return null;
  }
  const id = tag[1].match(/\bdata-scene-id="([^"]*)"/)?.[1];
  return { sceneId: id ? unescapeHtml(id) : null };
}

function isSceneBreak(node: Node): boolean {
  return node.type.name === "sceneBreak";
}

const ENTITIES: Record<string, string> = {
  "&amp;": "&",
  "&lt;": "<",
  "&gt;": ">",
  "&quot;": '"',
  "&#x27;": "'",
  "&#39;": "'",
};

export function unescapeHtml(text: string): string {
  return text.replace(/&(amp|lt|gt|quot|#x27|#39);/g, (match) => ENTITIES[match] ?? match);
}

function formatCss(attrs: FormatAttrs): string {
  const declarations: string[] = [];
  if (attrs.style) declarations.push(`font-style: ${attrs.style}`);
  if (attrs.weight) declarations.push(`font-weight: ${attrs.weight}`);
  if (attrs.family) declarations.push(`font-family: ${attrs.family}`);
  if (attrs.size) declarations.push(`font-size: ${attrs.size}`);
  if (attrs.decoration) declarations.push(`text-decoration: ${attrs.decoration}`);
  return declarations.join("; ");
}

/** The CSS that shows a format on screen. Browsers read `font-family: normal` as a font called "normal". */
function displayedFormatCss(attrs: FormatAttrs): string {
  return formatCss(attrs).replace("font-family: normal", "font-family: var(--font-wysiwyg)");
}

function formatKey(attrs: FormatAttrs): string {
  return `${attrs.style}\u241E${attrs.weight}\u241E${attrs.family}\u241E${attrs.size}\u241E${attrs.decoration}`;
}

function hasFormat(attrs: FormatAttrs): boolean {
  return Boolean(attrs.style || attrs.weight || attrs.family || attrs.size || attrs.decoration);
}

function formatFromStyle(style: string): FormatAttrs {
  const attrs: FormatAttrs = { ...UNSET_FORMAT };
  style.split(";").forEach((declaration) => {
    const [rawName, rawValue] = declaration.split(":", 2);
    if (rawValue === undefined) return;
    const name = rawName.trim().toLowerCase();
    const value = rawValue.trim();
    if (name === "font-style" && value === "underline") {
      // Underline was once written as a font style; it is now a decoration so
      // that text can be italic and underlined at once.
      attrs.decoration = "underline";
    } else if (name === "font-style" && (value === "italic" || value === "normal")) {
      attrs.style = value;
    } else if (name === "text-decoration" && (value === "underline" || value === "none")) {
      attrs.decoration = value;
    } else if (name === "font-weight" && (value === "bold" || value === "normal")) {
      attrs.weight = value;
    } else if (name === "font-family" && (value === "monospace" || value === "normal")) {
      attrs.family = value;
    } else if (name === "font-size" && /^\d+(\.\d+)?em$/.test(value) && Number.parseFloat(value) > 0) {
      attrs.size = value;
    }
  });
  return attrs;
}

function formatFromAttributes(attrs: string): FormatAttrs | null {
  const style = attrs.match(/\bstyle="([^"]*)"/);
  if (!style) return null;
  const parsed = formatFromStyle(unescapeHtml(style[1]));
  return hasFormat(parsed) ? parsed : null;
}

function markFormat(attrs: FormatAttrs): FormatAttrs {
  return { ...attrs };
}

export function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#x27;");
}

interface SpanAttrs {
  ids: Array<string | null>;
  layouts: Array<ParagraphLayout | null>;
  speakers: string[][];
}

/** A paragraph span's `data-speakers` entries, as written; the attribute is the writer's, never derived. */
function speakersFromAttributes(attrs: string): string[] {
  const value = attrs.match(/\bdata-speakers="([^"]*)"/);
  if (!value) return [];
  return unescapeHtml(value[1])
    .split(",")
    .map((entry) => entry.trim())
    .filter((entry) => entry !== "");
}

/** Read a span's layout, accepting legacy `data-quote-type` as final fallback. */
function layoutFromAttributes(attrs: string): ParagraphLayout | null {
  const kind = attrs.match(/\bdata-layout-kind="([^"]*)"/);
  const variant = attrs.match(/\bdata-layout-variant="([^"]*)"/);
  if (kind || variant) {
    const layout = {
      kind: unescapeHtml(kind?.[1] ?? "normal"),
      variant: unescapeHtml(variant?.[1] ?? ""),
    };
    return isParagraphLayout(layout) ? layout : null;
  }
  const legacy = attrs.match(/\bdata-quote-type="([^"]*)"/);
  if (!legacy) {
    return null;
  }
  const type = unescapeHtml(legacy[1]);
  if (type === "reading" || type === "writing") {
    return { kind: "quoted", variant: type };
  }
  return type === "" ? NORMAL_LAYOUT : null;
}

function extractSpanAttrs(buffer: string): SpanAttrs {
  const hadFrontMatter = FRONT_MATTER_RE.test(buffer);
  const withoutFrontMatter = buffer.replace(FRONT_MATTER_RE, "");
  const body = hadFrontMatter ? withoutFrontMatter.replace(/^\n/, "") : withoutFrontMatter;
  const ids: Array<string | null> = [];
  const layouts: Array<ParagraphLayout | null> = [];
  const speakers: string[][] = [];
  body.split("\n\n").forEach((block) => {
    const open = block.match(/<span\b([^>]*)>/);
    if (!open) {
      ids.push(null);
      layouts.push(null);
      speakers.push([]);
      return;
    }
    const attr = open[1].match(/\bdata-par-id="([^"]*)"/);
    ids.push(attr ? unescapeHtml(attr[1]) : null);
    layouts.push(layoutFromAttributes(open[1]));
    speakers.push(speakersFromAttributes(open[1]));
  });
  return { ids, layouts, speakers };
}

/**
 * The canonical *buffer*'s paragraph ids mapped to the character titles their
 * `data-mentions` attribute lists. The backend writes that attribute from the
 * stored MENTIONS verdicts, so it reflects the paragraph's last saved state.
 */
export function paragraphMentions(buffer: string): Map<string, string[]> {
  const mentions = new Map<string, string[]>();
  for (const open of buffer.replace(FRONT_MATTER_RE, "").matchAll(/<span\b([^>]*)>/g)) {
    const id = open[1].match(/\bdata-par-id="([^"]*)"/)?.[1];
    const titles = open[1].match(/\bdata-mentions="([^"]*)"/)?.[1];
    if (id !== undefined && titles !== undefined) {
      mentions.set(
        unescapeHtml(id),
        unescapeHtml(titles)
          .split(",")
          .map((title) => title.trim())
          .filter((title) => title !== ""),
      );
    }
  }
  return mentions;
}

function entryForOrdinal(entries: string[], ordinal: number): string | null {
  return entries.filter((entry) => entry.startsWith(`${ordinal}:`)).at(-1) ?? null;
}

/** The `data-speakers` entry *buffer* holds for *ordinal* of the paragraph with *paragraphId*, or null when it holds none. */
export function speakerEntryIn(buffer: string, paragraphId: string, ordinal: number): string | null {
  const { ids, speakers } = extractSpanAttrs(buffer);
  return entryForOrdinal(speakers[ids.indexOf(paragraphId)] ?? [], ordinal);
}

function layoutKey(layout: ParagraphLayout): string {
  return `${layout.kind}\u241E${layout.variant}`;
}

function layoutOf(paragraph: Node): ParagraphLayout {
  const layout = {
    kind: paragraph.attrs.layoutKind ?? "normal",
    variant: paragraph.attrs.layoutVariant ?? "",
  };
  return isParagraphLayout(layout) ? layout : NORMAL_LAYOUT;
}

/** The per-paragraph layouts of *doc*, in order — the dirty check's comparison. */
function signatureFromDoc(doc: Node): string {
  const types: string[] = [];
  doc.forEach((paragraph) => {
    if (isSceneBreak(paragraph)) {
      types.push("scene");
      return;
    }
    const speakers = paragraph.attrs.speakers as string[];
    types.push(speakers.length > 0 ? `${layoutKey(layoutOf(paragraph))}\u241E${speakers.join(",")}` : layoutKey(layoutOf(paragraph)));
  });
  return types.join("\u241F");
}

/** The canonical *buffer*'s per-paragraph layouts and speaker corrections, in order — see `WysiwygView.layoutSignature`. */
export function layoutSignatureOf(buffer: string): string {
  const { ids, layouts, speakers } = extractSpanAttrs(buffer);
  return signatureFromDoc(bufferToDocWithIds(chapterBody(buffer), ids, layouts, speakers));
}

/** The *buffer*'s front matter block, without the line break that ends it, or an empty string when it has none. */
export function frontMatterOf(buffer: string): string {
  return buffer.match(FRONT_MATTER_RE)?.[0].trimEnd() ?? "";
}

function bodyWithoutFrontMatter(buffer: string): string {
  const hadFrontMatter = FRONT_MATTER_RE.test(buffer);
  const body = buffer.replace(FRONT_MATTER_RE, "");
  return hadFrontMatter ? body.replace(/^\n/, "") : body;
}

export function editorBody(buffer: string): string {
  return bodyWithoutFrontMatter(buffer);
}

export function chapterBody(buffer: string): string {
  const hadFrontMatter = FRONT_MATTER_RE.test(buffer);
  const withoutFrontMatter = buffer.replace(FRONT_MATTER_RE, "");
  const body = withoutFrontMatter
    .split("\n")
    .filter((line) => !PURE_SPAN_LINE_RE.test(line))
    .map((line) => (sceneBreakLine(line) ? SHOWN_SCENE_BREAK : unescapeHtml(line.replace(SPAN_TAG_RE, ""))))
    .join("\n");
  return hadFrontMatter ? body.replace(/^\n/, "") : body;
}

export interface ChapterParagraph {
  id: string | null;
  text: string;
}

/** The canonical *buffer*'s paragraphs — span markup stripped, each with its id. */
export function chapterParagraphs(buffer: string): ChapterParagraph[] {
  const hadFrontMatter = FRONT_MATTER_RE.test(buffer);
  const body = buffer.replace(FRONT_MATTER_RE, "");
  const normalized = hadFrontMatter ? body.replace(/^\n/, "") : body;
  return normalized
    .split(/\n\n+/)
    .map((block) => {
      const open = block.match(/<span\b([^>]*)>/);
      const id = open ? (open[1].match(/\bdata-par-id="([^"]*)"/)?.[1] ?? null) : null;
      const text = block
        .split("\n")
        .filter((line) => !PURE_SPAN_LINE_RE.test(line) && !sceneBreakLine(line))
        .map((line) => unescapeHtml(line.replace(SPAN_TAG_RE, "")))
        .join("\n")
        .trim();
      return { id, text };
    })
    .filter((paragraph) => paragraph.text !== "");
}

interface BodyBlock {
  blanksBefore: number;
  lines: string[];
}

function parseBodyBlocks(body: string): BodyBlock[] {
  if (body.length === 0) {
    return [];
  }
  const blocks: BodyBlock[] = [];
  let pendingBlanks = 0;
  let current: string[] | null = null;
  let currentBlanks = 0;
  for (const line of body.split("\n")) {
    if (line === "") {
      pendingBlanks += 1;
      if (current) {
        blocks.push({ blanksBefore: currentBlanks, lines: current });
        current = null;
      }
    } else if (current) {
      current.push(line);
    } else {
      current = [line];
      currentBlanks = pendingBlanks;
      pendingBlanks = 0;
    }
  }
  if (current) {
    blocks.push({ blanksBefore: currentBlanks, lines: current });
  } else if (pendingBlanks > 0) {
    blocks.push({ blanksBefore: pendingBlanks, lines: [] });
  }
  return blocks;
}

interface SpeakerAttrs {
  title: string;
  utterance: string;
}

interface TextSegment {
  text: string;
  format: FormatAttrs | null;
  character?: string | null;
  speaker?: SpeakerAttrs | null;
}

function sameSpeaker(a: SpeakerAttrs | null | undefined, b: SpeakerAttrs | null | undefined): boolean {
  return (a ?? null) === null ? (b ?? null) === null : b != null && a!.title === b.title && a!.utterance === b.utterance;
}

function appendSegment(
  segments: TextSegment[],
  text: string,
  format: FormatAttrs | null,
  character: string | null = null,
  speaker: SpeakerAttrs | null = null,
): void {
  if (!text) return;
  const previous = segments[segments.length - 1];
  if (
    previous &&
    formatKey(previous.format ?? UNSET_FORMAT) === formatKey(format ?? UNSET_FORMAT) &&
    (previous.character ?? null) === character &&
    sameSpeaker(previous.speaker, speaker)
  ) {
    previous.text += text;
  } else {
    segments.push({ text, format, character, speaker });
  }
}

function speakerFromAttributes(attrs: string): SpeakerAttrs | null {
  const title = attrs.match(/\bspeaker="([^"]*)"/);
  const utterance = attrs.match(/\butterance="([^"]*)"/);
  return title && utterance ? { title: unescapeHtml(title[1]), utterance: unescapeHtml(utterance[1]) } : null;
}

function characterFromAttributes(attrs: string): string | null {
  const title = attrs.match(/\bcharacter="([^"]*)"/);
  return title ? unescapeHtml(title[1]) : null;
}

function parseLine(line: string): TextSegment[] {
  const segments: TextSegment[] = [];
  // Every span pushes one entry, so its closing tag pops its own: a span
  // without formatting (such as a character name span) inherits the
  // formatting around it, and a span without `character` the name around it.
  const stack: Array<{ format: FormatAttrs | null; character: string | null; speaker: SpeakerAttrs | null }> = [];
  const top = () => stack[stack.length - 1] ?? { format: null, character: null, speaker: null };
  const tag = /<span\b([^>]*)>|<\/span>/g;
  let cursor = 0;
  let match: RegExpExecArray | null;
  while ((match = tag.exec(line)) !== null) {
    appendSegment(segments, unescapeHtml(line.slice(cursor, match.index)), top().format, top().character, top().speaker);
    if (match[0].startsWith("</")) {
      stack.pop();
    } else {
      const format = formatFromAttributes(match[1]);
      const enclosing = top();
      let merged = enclosing.format;
      if (format) {
        merged = { ...(enclosing.format ?? UNSET_FORMAT) };
        if (format.style) merged.style = format.style;
        if (format.weight) merged.weight = format.weight;
        if (format.family) merged.family = format.family;
        if (format.size) merged.size = format.size;
        if (format.decoration) merged.decoration = format.decoration;
      }
      stack.push({
        format: merged,
        character: characterFromAttributes(match[1]) ?? enclosing.character,
        speaker: speakerFromAttributes(match[1]) ?? enclosing.speaker,
      });
    }
    cursor = tag.lastIndex;
  }
  appendSegment(segments, unescapeHtml(line.slice(cursor)), top().format, top().character, top().speaker);
  return segments;
}

function trimSegmentsEnd(segments: TextSegment[]): TextSegment[] {
  const trimmed = segments.map((segment) => ({ ...segment }));
  const last = trimmed[trimmed.length - 1];
  if (last) last.text = last.text.replace(/[ \t]+$/, "");
  return trimmed.filter((segment) => segment.text !== "");
}

function lineContent(line: string): { segments: TextSegment[]; hardBreak: boolean } {
  const segments = trimSegmentsEnd(parseLine(line));
  const visible = segments.map((segment) => segment.text).join("");
  if (!visible.endsWith("\\")) return { segments, hardBreak: false };
  const withoutBreak = segments.map((segment) => ({ ...segment }));
  const last = withoutBreak[withoutBreak.length - 1];
  if (last) last.text = last.text.slice(0, -1);
  return { segments: withoutBreak.filter((segment) => segment.text !== ""), hardBreak: true };
}

function segmentsToNodes(segments: TextSegment[]): Node[] {
  return segments
    .filter((segment) => segment.text)
    .map((segment) =>
      schema.text(segment.text, [
        ...(segment.format ? [schema.mark(FORMAT, markFormat(segment.format))] : []),
        ...(segment.character ? [schema.mark(CHARACTER_NAME, { title: segment.character })] : []),
        ...(segment.speaker ? [schema.mark(SPEAKER, { title: segment.speaker.title, utterance: segment.speaker.utterance })] : []),
      ]),
    );
}

function paragraphContent(block: BodyBlock): Node[] {
  const content: Node[] = [];
  const lines = block.lines.filter((line) => !PURE_SPAN_LINE_RE.test(line));
  lines.forEach((line, index) => {
    const { segments, hardBreak } = lineContent(line);
    content.push(...segmentsToNodes(segments));
    if (hardBreak) {
      content.push(schema.node("hardBreak"));
      return;
    }
    if (index < lines.length - 1) {
      content.push(schema.text(" ", [schema.mark(SENTENCE_BREAK)]));
    }
  });
  return content;
}

/** The lines of *block* cut at each scene-break line, with the breaks between them. */
function splitAtSceneBreaks(block: BodyBlock): Array<BodyBlock | { sceneId: string | null }> {
  const pieces: Array<BodyBlock | { sceneId: string | null }> = [];
  let lines: string[] = [];
  for (const line of block.lines) {
    const rule = sceneBreakLine(line);
    if (rule) {
      pieces.push({ blanksBefore: 0, lines }, rule);
      lines = [];
    } else {
      lines.push(line);
    }
  }
  pieces.push({ blanksBefore: 0, lines });
  return pieces;
}

function hasText(block: BodyBlock): boolean {
  return block.lines.some((line) => !PURE_SPAN_LINE_RE.test(line) && line.trim() !== "");
}

/**
 * The nodes one block of the body becomes. A scene-break line splits a paragraph: the first part with text keeps the
 * paragraph's id and speaker corrections, which count that paragraph's quotes, and every part keeps the layout.
 */
function blockNodes(block: BodyBlock, id: string | null, layout: ParagraphLayout, speakerEntries: string[]): Node[] {
  const pieces = splitAtSceneBreaks(block);
  const paragraphNode = (piece: BodyBlock, pieceId: string | null, entries: string[]): Node =>
    schema.node(
      "paragraph",
      { blanksBefore: piece.blanksBefore, id: pieceId, layoutKind: layout.kind, layoutVariant: layout.variant, speakers: entries },
      paragraphContent(piece),
    );
  if (pieces.length === 1) {
    return [paragraphNode(block, id, speakerEntries)];
  }
  const nodes: Node[] = [];
  let unclaimedId = id;
  let unclaimedSpeakers = speakerEntries;
  pieces.forEach((piece, position) => {
    const blanksBefore = position === 0 ? block.blanksBefore : 0;
    if (!("lines" in piece)) {
      nodes.push(schema.node("sceneBreak", { blanksBefore, sceneId: piece.sceneId }));
    } else if (hasText(piece)) {
      nodes.push(paragraphNode({ ...piece, blanksBefore }, unclaimedId, unclaimedSpeakers));
      unclaimedId = null;
      unclaimedSpeakers = [];
    }
  });
  return nodes;
}

/** Replace the caret's paragraph with a scene break when its whole text is a typed rule, and move on to a new paragraph. */
function turnRuleIntoSceneBreak(state: EditorState, dispatch: ((tr: Transaction) => void) | undefined): boolean {
  const { $from } = state.selection;
  const paragraph = $from.parent;
  const rule = paragraph.type.name === "paragraph" ? sceneBreakLine(paragraph.textContent) : null;
  if (rule === null || rule.sceneId !== null) {
    return false;
  }
  if (dispatch) {
    const start = $from.before();
    const sceneBreak = schema.node("sceneBreak", { blanksBefore: paragraph.attrs.blanksBefore });
    const tr = state.tr.replaceWith(start, start + paragraph.nodeSize, [sceneBreak, schema.node("paragraph")]);
    dispatch(tr.setSelection(TextSelection.create(tr.doc, start + sceneBreak.nodeSize + 1)).scrollIntoView());
  }
  return true;
}

export function bufferToDoc(body: string) {
  return bufferToDocWithIds(body, []);
}

export function bufferToDocWithIds(
  body: string,
  ids: Array<string | null>,
  layouts: Array<ParagraphLayout | null> = [],
  speakers: string[][] = [],
) {
  const blocks = parseBodyBlocks(body);
  const paragraphs =
    blocks.length > 0
      ? blocks.flatMap((block, index) => blockNodes(block, ids[index] ?? null, layouts[index] ?? NORMAL_LAYOUT, speakers[index] ?? []))
      : [
          schema.node("paragraph", {
            blanksBefore: 0,
            id: null,
            layoutKind: NORMAL_LAYOUT.kind,
            layoutVariant: NORMAL_LAYOUT.variant,
          }),
        ];
  return schema.node("doc", {}, paragraphs);
}

function formatOfNode(node: Node): FormatAttrs | null {
  const mark = node.marks.find((candidate) => candidate.type.name === FORMAT);
  if (!mark) return null;
  return {
    style: mark.attrs.style ?? "",
    weight: mark.attrs.weight ?? "",
    family: mark.attrs.family ?? "",
    size: mark.attrs.size ?? "",
    decoration: mark.attrs.decoration ?? "",
  };
}

function segmentsToMarkdown(segments: TextSegment[], escapeText = true, emitFormatting = true): string {
  const parts: string[] = [];
  segments.forEach((segment) => {
    const text = escapeText ? escapeHtml(segment.text) : segment.text;
    if (emitFormatting && segment.format && hasFormat(segment.format)) {
      parts.push(`<span style="${escapeHtml(formatCss(segment.format))}">${text}</span>`);
    } else {
      parts.push(text);
    }
  });
  return parts.join("");
}

function serializeParagraph(paragraph: Node, escapeText = true, emitFormatting = true): string {
  const sentences: string[] = [];
  let pending: TextSegment[] = [];
  const flush = (suffix = ""): void => {
    const trimmed = trimSegmentsEnd(pending);
    if (suffix) appendSegment(trimmed, suffix, null);
    pending = [];
    // A blank line would end the paragraph, and deleting a sentence leaves its sentence break behind.
    if (trimmed.some((segment) => segment.text.trim() !== "")) {
      sentences.push(segmentsToMarkdown(trimmed, escapeText, emitFormatting));
    }
  };
  paragraph.forEach((node) => {
    if (node.isText && node.text) {
      // Deleting the sentence between two breaks merges them into one text node.
      if (/^ +$/.test(node.text) && node.marks.some((mark) => mark.type.name === SENTENCE_BREAK)) {
        flush();
      } else {
        appendSegment(pending, node.text, formatOfNode(node));
      }
    } else if (node.type.name === "hardBreak") {
      flush("\\");
    }
  });
  flush();
  return sentences.join("\n");
}

/** The line breaks before *node*: a blank line before anything but the first block, unless it is an empty paragraph. */
function separatorBefore(node: Node, isFirst: boolean): number {
  const blanks = node.attrs.blanksBefore ?? 0;
  return !isFirst && (node.childCount > 0 || isSceneBreak(node)) ? (blanks > 0 ? blanks + 1 : 2) : blanks;
}

export function docToString(doc: Node): string {
  const parts: string[] = [];
  let isFirst = true;
  doc.forEach((paragraph) => {
    const shown = isSceneBreak(paragraph) ? SHOWN_SCENE_BREAK : serializeParagraph(paragraph, false, false);
    parts.push("\n".repeat(separatorBefore(paragraph, isFirst)) + shown);
    isFirst = false;
  });
  return parts.join("");
}

/**
 * The canonical span form of *doc*, without the paragraphs whose text has all
 * been deleted. Each paragraph listed in *mentions* keeps
 * its `data-mentions` attribute, so a switch to the raw view and back still
 * knows which characters the paragraphs mention.
 */
export function docToCanonical(doc: Node, mentions: ReadonlyMap<string, string[]> = new Map()): string {
  const parts: string[] = [];
  const seen = new Set<string>();
  let isFirst = true;
  doc.forEach((paragraph) => {
    const separator = separatorBefore(paragraph, isFirst);
    if (isSceneBreak(paragraph)) {
      const sceneId = paragraph.attrs.sceneId as string | null;
      // A break typed here has no id yet: the server gives it one when the chapter is saved.
      parts.push("\n".repeat(separator) + (sceneId ? `<hr data-scene-id="${escapeHtml(sceneId)}">` : "---"));
      isFirst = false;
      return;
    }
    let id: string | null = paragraph.attrs.id ?? null;
    if (id !== null && serializeParagraph(paragraph) === "") {
      return;
    }
    if (id !== null) {
      if (seen.has(id)) {
        id = null;
      } else {
        seen.add(id);
      }
    }
    const lines = serializeParagraph(paragraph, id !== null);
    const quote =
      paragraph.attrs.layoutKind === "quoted"
        ? ` data-layout-kind="quoted" data-layout-variant="${escapeHtml(paragraph.attrs.layoutVariant)}"`
        : "";
    const body =
      id !== null
        ? `<span data-par-id="${escapeHtml(id)}"${mentionsAttribute(mentions.get(id))}${speakersAttribute(paragraph.attrs.speakers)}${quote}>\n${lines}\n</span>`
        : lines;
    parts.push("\n".repeat(separator) + body);
    isFirst = false;
  });
  return parts.join("");
}

function speakersAttribute(entries: string[]): string {
  return entries.length > 0 ? ` data-speakers="${escapeHtml(entries.join(","))}"` : "";
}

function mentionsAttribute(titles: string[] | undefined): string {
  return titles && titles.length > 0 ? ` data-mentions="${escapeHtml(titles.join(","))}"` : "";
}

export function findHeadingLines(
  buffer: string,
  md: ReturnType<typeof MarkdownIt>,
): Set<number> {
  const headings = new Set<number>();
  for (const token of md.parse(buffer, {})) {
    if (token.type === "heading_open" && token.map) {
      headings.add(token.map[0]);
    }
  }
  return headings;
}

const headingMarkupKey = new PluginKey<DecorationSet>("heading-markup");

function headingDecorations(md: ReturnType<typeof MarkdownIt>): Plugin<DecorationSet> {
  const compute = (doc: Node) => {
    const text = docToString(doc);
    const headings = findHeadingLines(text, md);
    const decorations: Decoration[] = [];
    let line = 0;
    doc.forEach((node, offset) => {
      line += node.attrs.blanksBefore ?? 0;
      if (headings.has(line)) {
        decorations.push(
          Decoration.node(offset, offset + node.nodeSize, { class: "prose-heading" }),
        );
      }
      line += serializeParagraph(node).split("\n").length;
    });
    return DecorationSet.create(doc, decorations);
  };

  return new Plugin({
    key: headingMarkupKey,
    state: {
      init: (_config, state) => compute(state.doc),
      apply: (_tr, _old, _oldState, newState) => compute(newState.doc),
    },
    props: {
      decorations: (state) => headingMarkupKey.getState(state) ?? DecorationSet.empty,
    },
  });
}

const filteredMentionKey = new PluginKey<ReadonlySet<string>>("filtered-mention");

/** Give every paragraph whose id the plugin's state holds the class *className*. */
function paragraphClassPlugin(key: PluginKey<ReadonlySet<string>>, className: string): Plugin<ReadonlySet<string>> {
  return new Plugin({
    key,
    state: {
      init: (): ReadonlySet<string> => new Set<string>(),
      apply: (tr, ids) => (tr.getMeta(key) as ReadonlySet<string> | undefined) ?? ids,
    },
    props: {
      decorations: (state) => {
        const ids = key.getState(state);
        if (!ids || ids.size === 0) {
          return DecorationSet.empty;
        }
        const decorations: Decoration[] = [];
        state.doc.forEach((node, offset) => {
          if (ids.has(node.attrs.id)) {
            decorations.push(Decoration.node(offset, offset + node.nodeSize, { class: className }));
          }
        });
        return DecorationSet.create(state.doc, decorations);
      },
    },
  });
}

const mentionHighlightKey = new PluginKey<CharacterMarks>("mention-highlight");
const filteredSpeechKey = new PluginKey<CharacterMarks>("filtered-speech");

interface CharacterMarks {
  title: string | null;
  decorations: DecorationSet;
}

/** Give the text under every *markName* mark titled with the plugin's character the class *className*. */
function characterMarksPlugin(key: PluginKey<CharacterMarks>, markName: string, className: string): Plugin<CharacterMarks> {
  const decorate = (doc: Node, title: string | null): DecorationSet => {
    if (title === null) {
      return DecorationSet.empty;
    }
    const decorations: Decoration[] = [];
    doc.descendants((node, pos) => {
      if (node.isText && node.marks.some((mark) => mark.type.name === markName && mark.attrs.title === title)) {
        decorations.push(Decoration.inline(pos, pos + node.nodeSize, { class: className }));
      }
    });
    return DecorationSet.create(doc, decorations);
  };
  return new Plugin({
    key,
    state: {
      init: (): CharacterMarks => ({ title: null, decorations: DecorationSet.empty }),
      apply: (tr, marks, _oldState, newState) => {
        const title = tr.getMeta(key) as string | null | undefined;
        if (title !== undefined) {
          return { title, decorations: decorate(newState.doc, title) };
        }
        return tr.docChanged ? { title: marks.title, decorations: decorate(newState.doc, marks.title) } : marks;
      },
    },
    props: {
      decorations: (state) => key.getState(state)?.decorations ?? DecorationSet.empty,
    },
  });
}

const wordNotesKey = new PluginKey<DecorationSet>("word-notes");

/** The space between a note's tooltip and the marked text, in pixels; `.note-tooltip` in the styles keeps the same. */
const NOTE_TOOLTIP_GAP = 4;

/** The innermost point-of-view or word-note mark that *target* is in, or null. */
function markAt(target: EventTarget | null): Element | null {
  return target instanceof Element ? target.closest(".pov-problem, .word-note, .wavering-line") : null;
}
const povProblemsKey = new PluginKey<DecorationSet>("pov-problems");
const waveringLinesKey = new PluginKey<DecorationSet>("wavering-lines");

/** What a note's decoration carries: the text it was made for, and what to tell the writer about it. */
export interface NoteSpec {
  text: string;
  message: string;
}

/** Show the marks set under *key*; an edit moves them with the text and drops the mark of edited text. */
function notesPlugin(key: PluginKey<DecorationSet>): Plugin<DecorationSet> {
  return new Plugin<DecorationSet>({
    key,
    state: {
      init: () => DecorationSet.empty,
      apply: (tr, marks) => {
        const replacement = tr.getMeta(key) as DecorationSet | undefined;
        if (replacement !== undefined) {
          return replacement;
        }
        if (!tr.docChanged) {
          return marks;
        }
        const moved = marks.map(tr.mapping, tr.doc);
        return moved.remove(
          moved.find().filter((mark) => textByPosition(tr.doc, mark.from, mark.to) !== (mark.spec as NoteSpec).text),
        );
      },
    },
    props: {
      decorations: (state) => key.getState(state) ?? DecorationSet.empty,
    },
  });
}

/** The text between two positions, with one character for each position a paragraph's content takes up. */
function textByPosition(node: Node, from: number, to: number): string {
  return node.textBetween(from, to, " ", "\n");
}

/** A range of a paragraph's text to mark, and what to tell the writer about it. */
interface ParagraphNote {
  start: number;
  end: number;
  message: string;
}

/** A sentence marked for its point of view, and what is said of it. */
export interface MarkedPovSentence {
  sentence: string;
  messages: string[];
}

/** A paragraph's point-of-view problems by its text; undefined where it has not been judged. */
export type PovProblemsFor = (text: string) => PovProblem[] | undefined;

const filteredWordsKey = new PluginKey<MarkedWords>("filtered-words");
const searchWordsKey = new PluginKey<MarkedWords>("search-words");

interface MarkedWords {
  words: SearchQuery | null;
  matches: WordRange[];
  decorations: DecorationSet;
}

/** Give the words of each paragraph that match the plugin's words the class *className*. */
function markedWordsPlugin(key: PluginKey<MarkedWords>, className: string): Plugin<MarkedWords> {
  const markWords = (doc: Node, words: SearchQuery | null): MarkedWords => {
    if (words === null) {
      return { words, matches: [], decorations: DecorationSet.empty };
    }
    const matches: WordRange[] = [];
    doc.forEach((paragraph, paragraphPos) => {
      // Each character of the paragraph's text, with the document position it sits at; a hard
      // break reads as a newline, so words either side of it are still separated.
      let text = "";
      const positions: number[] = [];
      const characterTitles: Array<string | null> = [];
      paragraph.descendants((node, offset) => {
        const pos = paragraphPos + 1 + offset;
        if (node.isText) {
          text += node.text ?? "";
          const nameMark = node.marks.find((mark) => mark.type.name === "characterName");
          const title = nameMark ? String(nameMark.attrs.title) : null;
          for (let index = 0; index < (node.text ?? "").length; index += 1) {
            positions.push(pos + index);
            characterTitles.push(title);
          }
        } else if (node.isLeaf) {
          text += "\n";
          positions.push(pos);
          characterTitles.push(null);
        }
      });
      const ranges =
        typeof words === "string"
          ? wordRanges(text, words)
          : mergedRanges([...characterMarkRanges(characterTitles, words.titles), ...characterTextRanges(text, words)]);
      for (const { from, to } of ranges) {
        matches.push({ from: positions[from], to: positions[to - 1] + 1 });
      }
    });
    const decorations = matches.map(({ from, to }) => Decoration.inline(from, to, { class: className }));
    return { words, matches, decorations: DecorationSet.create(doc, decorations) };
  };
  return new Plugin({
    key,
    state: {
      init: (): MarkedWords => ({ words: null, matches: [], decorations: DecorationSet.empty }),
      apply: (tr, marked, _oldState, newState) => {
        const words = tr.getMeta(key) as SearchQuery | null | undefined;
        if (words !== undefined) {
          return markWords(newState.doc, words);
        }
        return tr.docChanged ? markWords(newState.doc, marked.words) : marked;
      },
    },
    props: {
      decorations: (state) => key.getState(state)?.decorations ?? DecorationSet.empty,
    },
  });
}

export interface WysiwygViewOptions {
  onChange?: (content: string) => void;
  onSelectionChange?: () => void;
  /** Enter with a selection: hand its context to the caller instead of splitting. */
  onEnterSelection?: (context: SelectionContext) => void;
  /** Enter with the caret in a diagnostic: hand it to the caller instead of splitting. */
  onEnterDiagnostic?: (diagnostic: WysiwygDiagnostic) => void;
}

export interface SelectionPoint {
  paragraphId: string | null;
  paragraphIndex: number;
  sentenceIndex: number;
  offset: number;
}

/** The paragraph whose check a cursor position selects. */
export interface ProofreadingParagraph {
  paragraphId: string | null;
  paragraphIndex: number;
  text: string;
  focus: { start: number; end: number } | null;
  contentStart: number;
  contentEnd: number;
}

/** A wire diagnostic mapped onto ProseMirror positions in the open document. */
export interface WysiwygDiagnostic extends Omit<ProofreadingDiagnostic, "pair"> {
  from: number;
  to: number;
  word: string;
  pair?: MappedQuotePair | null;
}

/** A quote pair mapped to document positions: what each side should become. */
export interface MappedQuotePair {
  replacement: string;
  from: number;
  to: number;
  partnerReplacement: string;
}

/** Map a wire pair's partner offsets onto document positions at *base*. */
export function mapQuotePair(
  diagnostic: ProofreadingDiagnostic,
  base: number,
  textLength: number,
): MappedQuotePair | undefined {
  const pair = diagnostic.pair;
  if (!pair) {
    return undefined;
  }
  const { partner_start, partner_end } = pair;
  if (
    !Number.isInteger(partner_start) ||
    !Number.isInteger(partner_end) ||
    partner_start < 0 ||
    partner_end > textLength ||
    partner_start >= partner_end
  ) {
    return undefined;
  }
  return {
    replacement: pair.replacement,
    from: base + partner_start,
    to: base + partner_end,
    partnerReplacement: pair.partner_replacement,
  };
}

/** The editor state a selected-text action needs, captured when it is chosen. */
/** A point's left edge and its line's top and bottom, in window coordinates. */
export interface ScreenEdge {
  left: number;
  top: number;
  bottom: number;
}

export interface SelectionContext {
  text: string;
  /** The first selected paragraph's text before the selection. */
  precedingText: string;
  /** The last selected paragraph's text after the selection. */
  followingText: string;
  paragraphIds: Array<string | null>;
  paragraphIndexes: number[];
  layout: ParagraphLayout;
  format: FormatAttrs;
  /** Whether the selection covers a whole paragraph (or all but one character of it). */
  wholeParagraph: boolean;
  start: SelectionPoint;
  end: SelectionPoint;
}

interface ParagraphSpan {
  node: Node;
  pos: number;
  index: number;
  contentStart: number;
  contentEnd: number;
}

function paragraphSpans(doc: Node): ParagraphSpan[] {
  const spans: ParagraphSpan[] = [];
  doc.forEach((node, offset) => {
    spans.push({
      node,
      pos: offset,
      index: spans.length,
      contentStart: offset + 1,
      contentEnd: offset + node.nodeSize - 1,
    });
  });
  return spans;
}

function spanText(span: ParagraphSpan): string {
  return textByPosition(span.node, 0, span.node.content.size);
}

interface ProofreadingState {
  diagnostics: WysiwygDiagnostic[];
  decorations: DecorationSet;
}

const proofreadingPluginKey = new PluginKey<ProofreadingState>("proofreading");

function proofreadingDecoration(diagnostic: WysiwygDiagnostic): Decoration {
  return Decoration.inline(diagnostic.from, diagnostic.to, {
    class: diagnostic.severity === "info" ? "proofreading-info" : "proofreading-warning",
    "data-severity": diagnostic.severity,
    title: diagnostic.message,
  });
}

function proofreadingPlugin(): Plugin<ProofreadingState> {
  return new Plugin<ProofreadingState>({
    key: proofreadingPluginKey,
    state: {
      init: () => ({ diagnostics: [], decorations: DecorationSet.empty }),
      apply: (tr, value) => {
        const set = tr.getMeta(proofreadingPluginKey) as WysiwygDiagnostic[] | undefined;
        if (set !== undefined) {
          const diagnostics = set.filter(
            (diagnostic) => diagnostic.from < diagnostic.to && diagnostic.to <= tr.doc.content.size,
          );
          return {
            diagnostics,
            decorations: DecorationSet.create(tr.doc, diagnostics.map(proofreadingDecoration)),
          };
        }
        if (!tr.docChanged) {
          return value;
        }
        const diagnostics = value.diagnostics
          .map((diagnostic) => {
            const from = tr.mapping.map(diagnostic.from);
            const to = tr.mapping.map(diagnostic.to);
            return { ...diagnostic, from, to, word: tr.doc.textBetween(from, to, " ") };
          })
          .filter((diagnostic) => diagnostic.from < diagnostic.to);
        return {
          diagnostics,
          decorations: DecorationSet.create(tr.doc, diagnostics.map(proofreadingDecoration)),
        };
      },
    },
    props: {
      decorations: (state) => proofreadingPluginKey.getState(state)?.decorations ?? null,
    },
  });
}

function characterNameAt(target: EventTarget | null): string | null {
  if (!(target instanceof Element)) {
    return null;
  }
  return target.closest("[data-character]")?.getAttribute("data-character") ?? null;
}

export class WysiwygView {
  readonly element: HTMLElement;
  private readonly options: WysiwygViewOptions;
  private innerView: EditorView | null = null;
  private lastFrontMatter: string | null = null;
  private mentionsByParagraph = new Map<string, string[]>();
  private language: string;

  private readonly enterCommand: Command = (state, dispatch, view) => {
    if (!state.selection.empty) {
      const context = this.selectionContext();
      if (context !== null) {
        this.options.onEnterSelection?.(context);
        return true;
      }
    } else {
      const diagnostic = this.diagnosticAtPos(state.selection.from);
      if (diagnostic !== null) {
        this.options.onEnterDiagnostic?.(diagnostic);
        return true;
      }
      if (turnRuleIntoSceneBreak(state, dispatch)) {
        return true;
      }
    }
    return splitBlock(state, dispatch, view);
  };

  constructor(options: WysiwygViewOptions = {}) {
    this.options = options;
    this.language = document.documentElement.lang || "en-US";
    this.element = document.createElement("div");
    this.element.dataset.testid = "wysiwyg-view";
    this.noteTooltip = document.createElement("div");
    this.noteTooltip.className = "note-tooltip";
    this.noteTooltip.hidden = true;
    this.element.append(this.noteTooltip);
    this.element.addEventListener("mouseover", (event) => {
      this.hoverCharacter(characterNameAt(event.target));
      this.showNoteTooltip(this.noteAt(event.target), markAt(event.target));
    });
    this.element.addEventListener("mouseleave", () => {
      this.hoverCharacter(null);
      this.hideNoteTooltip();
    });
    // The tooltip is placed against the window, so it would stay behind while the text scrolls away under it.
    this.element.addEventListener("wheel", () => this.hideNoteTooltip(), { passive: true });
  }

  private readonly noteTooltip: HTMLElement;

  private hideNoteTooltip(): void {
    this.noteTooltip.hidden = true;
  }

  /**
   * Shows *message* just above the first line of *mark*, or just below its last line when the window has no room
   * above; hides the tooltip when there is no message.
   */
  private showNoteTooltip(message: string | null, mark: Element | null): void {
    if (message === null || mark === null) {
      this.hideNoteTooltip();
      return;
    }
    const lines = mark.getClientRects();
    const firstLine = lines[0] ?? mark.getBoundingClientRect();
    const lastLine = lines[lines.length - 1] ?? firstLine;
    this.noteTooltip.textContent = message;
    this.noteTooltip.hidden = false;
    const below = firstLine.top - this.noteTooltip.getBoundingClientRect().height - NOTE_TOOLTIP_GAP < 0;
    this.noteTooltip.classList.toggle("note-tooltip--below", below);
    this.noteTooltip.style.left = `${below ? lastLine.left : firstLine.left}px`;
    this.noteTooltip.style.top = `${below ? lastLine.bottom : firstLine.top}px`;
  }

  /** What every note covering *target* says, a line for each, or null when it is in no marked text. */
  private noteAt(target: EventTarget | null): string | null {
    const notes = this.notesAt(target, [povProblemsKey, wordNotesKey, waveringLinesKey]);
    return notes.length > 0 ? notes.map((note) => note.message).join("\n") : null;
  }

  /** The marked sentence that *target* is in, or null when its text has no point-of-view mark. */
  povSentenceAt(target: EventTarget | null): MarkedPovSentence | null {
    const notes = this.notesAt(target, [povProblemsKey]);
    return notes.length > 0
      ? { sentence: notes[0].text, messages: notes.map(({ message }) => message) }
      : null;
  }

  private notesAt(target: EventTarget | null, keys: Array<PluginKey<DecorationSet>>): NoteSpec[] {
    const mark = markAt(target);
    if (mark === null || !this.innerView) {
      return [];
    }
    const { state } = this.innerView;
    const position = this.innerView.posAtDOM(mark, 0);
    return keys.flatMap((key) =>
      (key.getState(state) ?? DecorationSet.empty)
        .find(position, position + 1)
        .filter((note) => note.from <= position && position < note.to)
        .map((note) => note.spec as NoteSpec),
    );
  }

  /** Each note whose text the caret is in, or just before or after; nothing while text is selected. */
  notesAtCaret(): NoteSpec[] {
    if (!this.innerView) {
      return [];
    }
    const { state } = this.innerView;
    if (!state.selection.empty) {
      return [];
    }
    const caret = state.selection.head;
    return [povProblemsKey, wordNotesKey].flatMap((key) =>
      (key.getState(state) ?? DecorationSet.empty).find(caret, caret).map((note) => note.spec as NoteSpec),
    );
  }

  /** Each paragraph's text, as the offsets of a word note count it. */
  paragraphTexts(): string[] {
    return this.innerView ? paragraphSpans(this.innerView.state.doc).map((span) => spanText(span)) : [];
  }

  /** For each of `paragraphTexts()`, whether it is the first paragraph with text after a scene break. */
  scenesOpened(): boolean[] {
    if (!this.innerView) {
      return [];
    }
    let afterBreak = false;
    return paragraphSpans(this.innerView.state.doc).map((span) => {
      if (isSceneBreak(span.node)) {
        afterBreak = true;
        return false;
      }
      if (spanText(span).trim() === "") {
        return false;
      }
      const opens = afterBreak;
      afterBreak = false;
      return opens;
    });
  }

  /**
   * The caret's paragraph and the one with text before it ("" when there is none), and whether a scene break stands
   * between them; null when the caret's paragraph has no text.
   */
  caretParagraph(): { text: string; preceding: string; opensScene: boolean } | null {
    if (!this.innerView) {
      return null;
    }
    const { doc, selection } = this.innerView.state;
    const spans = paragraphSpans(doc);
    const span = this.paragraphAt(spans, selection.head);
    const text = span === null ? "" : spanText(span);
    if (span === null || text.trim() === "") {
      return null;
    }
    const before = spans.slice(0, span.index).reverse();
    const previous = before.findIndex((candidate) => spanText(candidate).trim() !== "");
    const between = previous === -1 ? before : before.slice(0, previous);
    return {
      text,
      preceding: previous === -1 ? "" : spanText(before[previous]),
      opensScene: between.some((candidate) => isSceneBreak(candidate.node)),
    };
  }

  /** Mark the words that *notesFor* names in each paragraph; a paragraph it has no answer for keeps its marks. */
  setWordNotes(notesFor: WordNotesFor): void {
    this.setNotes(wordNotesKey, "word-note", notesFor);
  }

  /** Mark the sentences at fault in each paragraph; a paragraph *problemsFor* has no answer for keeps its marks. */
  setPovProblems(problemsFor: PovProblemsFor): void {
    this.setNotes(povProblemsKey, "pov-problem", (text) =>
      problemsFor(text)
        ?.filter((problem) => !problem.ignored)
        .map((problem) => ({ start: problem.start, end: problem.end, message: povProblemText(problem).join("\n") })),
    );
  }

  clearPovProblems(): void {
    this.setNotes(povProblemsKey, "pov-problem", () => []);
  }

  private setNotes(
    key: PluginKey<DecorationSet>,
    className: string,
    notesFor: (text: string) => ParagraphNote[] | undefined,
  ): void {
    if (!this.innerView) {
      return;
    }
    const { state } = this.innerView;
    const shown = key.getState(state) ?? DecorationSet.empty;
    const marks = paragraphSpans(state.doc).flatMap((span) => {
      const text = spanText(span);
      const notes = notesFor(text);
      if (notes === undefined) {
        return shown.find(span.contentStart, span.contentEnd);
      }
      return notes.map(({ start, end, message }) => {
        const spec: NoteSpec = { text: text.slice(start, end), message };
        return Decoration.inline(span.contentStart + start, span.contentStart + end, { class: className }, spec);
      });
    });
    this.innerView.dispatch(state.tr.setMeta(key, DecorationSet.create(state.doc, marks)));
  }

  /** The point-of-view marks on show, by the text of the paragraph they are in. */
  private shownPovNotes(): Map<string, ParagraphNote[]> {
    const notes = new Map<string, ParagraphNote[]>();
    if (this.innerView) {
      const { state } = this.innerView;
      const shown = povProblemsKey.getState(state) ?? DecorationSet.empty;
      for (const span of paragraphSpans(state.doc)) {
        const marks = shown.find(span.contentStart, span.contentEnd);
        if (marks.length > 0) {
          notes.set(
            spanText(span),
            marks.map((mark) => ({
              start: mark.from - span.contentStart,
              end: mark.to - span.contentStart,
              message: (mark.spec as NoteSpec).message,
            })),
          );
        }
      }
    }
    return notes;
  }

  private hoveredCharacter: string | null = null;

  /** Highlight the names of the character whose name is under the pointer. */
  private hoverCharacter(title: string | null): void {
    if (title === this.hoveredCharacter) {
      return;
    }
    this.hoveredCharacter = title;
    this.highlightMentionsOf(title);
  }

  get view(): EditorView {
    if (!this.innerView) {
      throw new Error("WysiwygView is not mounted");
    }
    return this.innerView;
  }

  getLanguage(): string {
    return this.language;
  }

  setLanguage(lang: string): void {
    this.language = lang;
    this.innerView?.dom.setAttribute("lang", lang);
  }

  /** The paragraph and sentence the cursor is in, ready for a backend check. */
  currentProofreadingParagraph(): ProofreadingParagraph | null {
    if (!this.innerView) {
      return null;
    }
    const { from } = this.innerView.state.selection;
    const span = this.paragraphAt(paragraphSpans(this.innerView.state.doc), from);
    if (!span) {
      return null;
    }
    const text = span.node.textBetween(0, span.node.content.size, " ");
    const offset = Math.min(Math.max(from - span.contentStart, 0), span.node.content.size);
    const range =
      this.sentenceRanges(span.node).find(
        (candidate) => offset >= candidate.from && offset <= candidate.to,
      ) ?? null;
    const focus = range ? { start: range.from, end: range.to } : null;
    return {
      paragraphId: span.node.attrs.id ?? null,
      paragraphIndex: span.index,
      text,
      focus,
      contentStart: span.contentStart,
      contentEnd: span.contentEnd,
    };
  }

  /** Decorate *context*'s diagnostics and return them mapped to document positions. */
  setProofreadingDiagnostics(
    context: ProofreadingParagraph,
    diagnostics: ProofreadingDiagnostic[],
  ): WysiwygDiagnostic[] {
    if (!this.innerView) {
      return [];
    }
    const span = paragraphSpans(this.innerView.state.doc).find(
      (candidate) => candidate.index === context.paragraphIndex && candidate.contentStart === context.contentStart,
    );
    if (!span || span.node.textBetween(0, span.node.content.size, " ") !== context.text) {
      return [];
    }
    const mapped: WysiwygDiagnostic[] = [];
    diagnostics.forEach((diagnostic) => {
      const { start, end } = diagnostic;
      if (
        !Number.isInteger(start) ||
        !Number.isInteger(end) ||
        start < 0 ||
        end > context.text.length ||
        start >= end
      ) {
        return;
      }
      mapped.push({
        ...diagnostic,
        from: span.contentStart + start,
        to: span.contentStart + end,
        word: context.text.slice(start, end),
        pair: mapQuotePair(diagnostic, span.contentStart, context.text.length),
      });
    });
    this.innerView.dispatch(this.innerView.state.tr.setMeta(proofreadingPluginKey, mapped));
    return mapped;
  }

  clearProofreadingDiagnostics(): void {
    this.innerView?.dispatch(this.innerView.state.tr.setMeta(proofreadingPluginKey, []));
  }

  /** The diagnostic under a screen point, for the right-click actions. */
  diagnosticAtPoint(x: number, y: number): WysiwygDiagnostic | null {
    if (!this.innerView) {
      return null;
    }
    try {
      const at = this.innerView.posAtCoords({ left: x, top: y });
      return at ? this.diagnosticAtPos(at.pos) : null;
    } catch {
      return null;
    }
  }

  /** The diagnostic covering a document position, if one does. */
  diagnosticAtPos(pos: number): WysiwygDiagnostic | null {
    if (!this.innerView) {
      return null;
    }
    const diagnostics = proofreadingPluginKey.getState(this.innerView.state)?.diagnostics ?? [];
    return diagnostics.find((diagnostic) => pos >= diagnostic.from && pos <= diagnostic.to) ?? null;
  }

  /** Replace one diagnostic's range with *replacement* in one transaction. */
  applyProofreadingReplacement(
    diagnostic: WysiwygDiagnostic,
    replacement: string,
  ): boolean {
    if (!this.innerView) {
      return false;
    }
    const size = this.innerView.state.doc.content.size;
    if (diagnostic.from < 0 || diagnostic.to > size || diagnostic.from >= diagnostic.to) {
      return false;
    }
    this.innerView.dispatch(
      this.innerView.state.tr.insertText(replacement, diagnostic.from, diagnostic.to),
    );
    return true;
  }

  /** Apply a quote-pair fix — the flagged quote and its partner — in one transaction. */
  applyProofreadingPair(diagnostic: WysiwygDiagnostic): boolean {
    if (!this.innerView || !diagnostic.pair) {
      return false;
    }
    const size = this.innerView.state.doc.content.size;
    const edits = [
      { from: diagnostic.from, to: diagnostic.to, insert: diagnostic.pair.replacement },
      { from: diagnostic.pair.from, to: diagnostic.pair.to, insert: diagnostic.pair.partnerReplacement },
    ];
    if (edits.some((edit) => edit.from < 0 || edit.to > size || edit.from >= edit.to)) {
      return false;
    }
    const tr = this.innerView.state.tr;
    for (const edit of [...edits].sort((a, b) => b.from - a.from)) {
      tr.insertText(edit.insert, edit.from, edit.to);
    }
    this.innerView.dispatch(tr);
    return true;
  }

  /** Take the editable away (or give it back) while the panel is busy. */
  setEditable(enabled: boolean): void {
    this.innerView?.setProps({ editable: () => enabled });
  }

  /** Return keyboard focus to the editable, e.g. after a menu closes. */
  focus(): void {
    this.innerView?.focus();
  }

  /**
   * The selected text and where it starts and ends: the paragraph ids and
   * indexes it touches, each endpoint's sentence and character offset, and the
   * quote type they share. Empty selection, unmounted view, or a selection that
   * names no paragraph answer null.
   */
  selectionContext(): SelectionContext | null {
    if (!this.innerView) {
      return null;
    }
    const { from, to, empty } = this.innerView.state.selection;
    if (empty) {
      return null;
    }
    const doc = this.innerView.state.doc;
    const spans = paragraphSpans(doc);
    const touched = spans.filter(
      (span) => span.contentEnd > from && span.contentStart < to,
    );
    if (touched.length === 0) {
      return null;
    }
    const startSpan = this.paragraphAt(spans, from) ?? touched[0];
    const endSpan = this.paragraphAt(spans, to) ?? touched[touched.length - 1];
    const layouts = touched.map((span) => layoutOf(span.node));
    const first = layoutKey(layouts[0]);
    return {
      text: doc.textBetween(from, to, " "),
      precedingText: doc.textBetween(touched[0].contentStart, Math.max(from, touched[0].contentStart), " "),
      followingText: doc.textBetween(
        Math.min(to, touched[touched.length - 1].contentEnd),
        touched[touched.length - 1].contentEnd,
        " ",
      ),
      format: this.formatAt(from, to),
      paragraphIds: touched.map((span) => span.node.attrs.id ?? null),
      paragraphIndexes: touched.map((span) => span.index),
      layout: layouts.every((layout) => layoutKey(layout) === first) ? layouts[0] : NORMAL_LAYOUT,
      wholeParagraph:
        touched.length === 1 &&
        from - touched[0].contentStart + (touched[0].contentEnd - to) <= 1,
      start: this.selectionPoint(startSpan, from),
      end: this.selectionPoint(endSpan, to),
    };
  }

  /**
   * Where the selection starts and ends on screen, or null with nothing
   * selected or when the view cannot measure it.
   */
  selectionEdges(): { first: ScreenEdge; last: ScreenEdge } | null {
    if (!this.innerView) return null;
    const { from, to, empty } = this.innerView.state.selection;
    if (empty) return null;
    try {
      const start = this.innerView.coordsAtPos(from, 1);
      const end = this.innerView.coordsAtPos(to, -1);
      return {
        first: { left: start.left, top: start.top, bottom: start.bottom },
        last: { left: end.left, top: end.top, bottom: end.bottom },
      };
    } catch {
      return null;
    }
  }

  private formatAt(from: number, to: number): FormatAttrs {
    let found: FormatAttrs | null = null;
    this.innerView!.state.doc.nodesBetween(from, to, (node) => {
      if (found === null && node.isText) found = formatOfNode(node);
    });
    return found ?? { ...UNSET_FORMAT };
  }

  /**
   * Merge *patch* into each selected text node's own formatting, in one
   * transaction. A node left with no formatting loses the mark.
   */
  applyFormat(patch: FormatPatch): boolean {
    if (!this.innerView) return false;
    const { from, to, empty } = this.innerView.state.selection;
    if (empty || from >= to) return false;
    const tr = this.innerView.state.tr;
    this.innerView.state.doc.nodesBetween(from, to, (node, pos) => {
      if (!node.isText) return;
      const start = Math.max(pos, from);
      const end = Math.min(pos + node.nodeSize, to);
      const attrs: FormatAttrs = { ...(formatOfNode(node) ?? UNSET_FORMAT), ...patch };
      if (hasFormat(attrs)) {
        tr.addMark(start, end, schema.mark(FORMAT, attrs));
      } else {
        tr.removeMark(start, end, schema.marks.format);
      }
    });
    this.innerView.dispatch(tr);
    return true;
  }

  /**
   * Turn *toggle* off when every selected character already has it, and
   * otherwise on across the whole selection. Nothing selected changes nothing.
   */
  toggleFormat(toggle: FormatToggle): boolean {
    if (!this.innerView) return false;
    const { from, to, empty } = this.innerView.state.selection;
    if (empty || from >= to) return false;
    let everywhere = true;
    this.innerView.state.doc.nodesBetween(from, to, (node) => {
      if (node.isText && !hasToggle(formatOfNode(node) ?? UNSET_FORMAT, toggle)) everywhere = false;
    });
    return this.applyFormat(everywhere ? TOGGLE_OFF[toggle] : TOGGLE_ON[toggle]);
  }

  /** A key command for *toggle*, which takes the key even with nothing selected so the browser adds no formatting of its own. */
  private toggleCommand(toggle: FormatToggle): Command {
    return () => {
      this.toggleFormat(toggle);
      return true;
    };
  }

  private paragraphAt(spans: ParagraphSpan[], pos: number): ParagraphSpan | null {
    return (
      spans.find((span) => pos >= span.contentStart && pos <= span.contentEnd) ??
      spans.find((span) => span.contentStart > pos) ??
      spans[spans.length - 1] ??
      null
    );
  }

  private selectionPoint(span: ParagraphSpan, pos: number): SelectionPoint {
    const offset = Math.min(Math.max(pos - span.contentStart, 0), span.node.content.size);
    return {
      paragraphId: span.node.attrs.id ?? null,
      paragraphIndex: span.index,
      sentenceIndex: this.sentenceIndexAt(span.node, offset),
      offset,
    };
  }

  private sentenceIndexAt(paragraph: Node, offset: number): number {
    const ranges = this.sentenceRanges(paragraph);
    const index = ranges.findIndex((range) => offset >= range.from && offset <= range.to);
    return index === -1 ? Math.max(ranges.length - 1, 0) : index;
  }

  /**
   * Set the layout of the paragraphs named by *ids* (falling back to *indexes*
   * when an id is null, as on a paragraph not yet saved), in one transaction. A
   * paragraph that has no id gains one now, because the layout lives in the
   * canonical span.
   */
  setLayoutByIds(
    ids: Array<string | null>,
    indexes: number[],
    layout: ParagraphLayout,
  ): boolean {
    if (!this.innerView || ids.length === 0) {
      return false;
    }
    const doc = this.innerView.state.doc;
    const spans = paragraphSpans(doc);
    const targets = new Set<number>();
    ids.forEach((id, index) => {
      const byId = id === null ? undefined : spans.find((span) => span.node.attrs.id === id);
      const indexValue = indexes[index];
      const byIndex =
        typeof indexValue === "number" &&
        Number.isInteger(indexValue) &&
        indexValue >= 0 &&
        indexValue < spans.length
          ? spans[indexValue]
          : undefined;
      const target = byId ?? byIndex;
      if (target) {
        targets.add(target.pos);
      }
    });
    if (targets.size === 0) {
      return false;
    }
    const tr = this.innerView.state.tr;
    targets.forEach((pos) => {
      const node = doc.nodeAt(pos);
      if (!node || node.type.name !== "paragraph") {
        return;
      }
      tr.setNodeMarkup(pos, null, {
        ...node.attrs,
        id: node.attrs.id ?? crypto.randomUUID(),
        layoutKind: layout.kind,
        layoutVariant: layout.variant,
      });
    });
    this.innerView.dispatch(tr);
    return true;
  }

  setContent(buffer: string): void {
    const { ids, layouts, speakers } = extractSpanAttrs(buffer);
    const display = editorBody(buffer);
    this.lastFrontMatter = buffer.match(FRONT_MATTER_RE)?.[0] ?? null;
    this.mentionsByParagraph = paragraphMentions(buffer);
    this.hoveredCharacter = null;
    this.hideNoteTooltip();
    if (!this.innerView) {
      const state = EditorState.create({
        schema,
        doc: bufferToDocWithIds(display, ids, layouts, speakers),
        plugins: [history(), keymap({ Enter: this.enterCommand, "Shift-Enter": insertHardBreak, "Mod-z": undo, "Shift-Mod-z": redo, "Mod-y": redo, "Mod-i": this.toggleCommand("italic"), "Mod-b": this.toggleCommand("bold"), "Mod-u": this.toggleCommand("underline") }), keymap(baseKeymap), headingDecorations(new MarkdownIt()), proofreadingPlugin(), notesPlugin(wordNotesKey), notesPlugin(povProblemsKey), notesPlugin(waveringLinesKey), characterMarksPlugin(mentionHighlightKey, CHARACTER_NAME, "mention-highlight"), paragraphClassPlugin(filteredMentionKey, "filtered-mention"), characterMarksPlugin(filteredSpeechKey, SPEAKER, "filtered-speech"), markedWordsPlugin(filteredWordsKey, "filtered-words"), markedWordsPlugin(searchWordsKey, "search-words")],
      });
      this.innerView = new EditorView(this.element, {
        state,
        attributes: { spellcheck: "false" },
        dispatchTransaction: (tr) => {
          const prevSelection = this.innerView!.state.selection;
          const newState = this.innerView!.state.apply(tr);
          this.innerView!.updateState(newState);
          if (tr.docChanged) {
            this.options.onChange?.(docToString(newState.doc));
          }
          if (!newState.selection.eq(prevSelection)) {
            this.options.onSelectionChange?.();
          }
        },
      });
      this.innerView.dom.setAttribute("lang", this.language);
      this.applyFilteredMentions();
      this.applyFilteredSpeech();
      this.applyWaveringLines();
      this.applyFilteredWords();
      this.applySearchWords();
      return;
    }
    const povNotes = this.shownPovNotes();
    this.innerView.updateState(
      EditorState.create({
        schema,
        doc: bufferToDocWithIds(display, ids, layouts, speakers),
        plugins: [history(), keymap({ Enter: this.enterCommand, "Shift-Enter": insertHardBreak, "Mod-z": undo, "Shift-Mod-z": redo, "Mod-y": redo, "Mod-i": this.toggleCommand("italic"), "Mod-b": this.toggleCommand("bold"), "Mod-u": this.toggleCommand("underline") }), keymap(baseKeymap), headingDecorations(new MarkdownIt()), proofreadingPlugin(), notesPlugin(wordNotesKey), notesPlugin(povProblemsKey), notesPlugin(waveringLinesKey), characterMarksPlugin(mentionHighlightKey, CHARACTER_NAME, "mention-highlight"), paragraphClassPlugin(filteredMentionKey, "filtered-mention"), characterMarksPlugin(filteredSpeechKey, SPEAKER, "filtered-speech"), markedWordsPlugin(filteredWordsKey, "filtered-words"), markedWordsPlugin(searchWordsKey, "search-words")],
      }),
    );
    this.setNotes(povProblemsKey, "pov-problem", (text) => povNotes.get(text));
    this.applyFilteredMentions();
    this.applyFilteredSpeech();
    this.applyWaveringLines();
    this.applyFilteredWords();
    this.applySearchWords();
  }

  content(): string {
    const body = this.innerView ? docToCanonical(this.innerView.state.doc, this.mentionsByParagraph) : "";
    const frontMatter = this.lastFrontMatter ? this.lastFrontMatter.replace(/\r?\n$/, "") : null;
    return frontMatter === null ? body : frontMatter + "\n\n" + body;
  }

  frontMatter(): string {
    return frontMatterOf(this.lastFrontMatter ?? "");
  }

  /** Replace the front matter the next save carries, leaving the text and its undo history alone. */
  setFrontMatter(block: string): void {
    this.lastFrontMatter = `${block}\n`;
  }

  plainContent(): string {
    return this.innerView ? docToString(this.innerView.state.doc) : "";
  }

  /**
   * The open doc's per-paragraph layouts, in order.
   *
   * `plainContent()` cannot see them — they are node attributes, not text —
   * so the dirty check reads this beside it.
   */
  layoutSignature(): string {
    if (!this.innerView) {
      return "";
    }
    return signatureFromDoc(this.innerView.state.doc);
  }

  /** The position spans of the sentences of one paragraph node, in content coordinates. */
  private sentenceRanges(paragraph: Node): Array<{ from: number; to: number }> {
    const ranges: Array<{ from: number; to: number }> = [];
    let start = 0;
    let pos = 0;
    paragraph.forEach((child) => {
      const childStart = pos;
      pos += child.nodeSize;
      const breaks =
        child.isText &&
        child.text === " " &&
        child.marks.some((mark) => mark.type.name === SENTENCE_BREAK)
          ? true
          : child.type.name === "hardBreak";
      if (breaks) {
        ranges.push({ from: start, to: childStart });
        start = pos;
      }
    });
    ranges.push({ from: start, to: pos });
    return ranges.filter((range) => range.from < range.to);
  }

  /** The speaker mark just before or just after the caret, or null when the caret is in no marked quote. */
  speakerAtCaret(): CaretSpeaker | null {
    if (!this.innerView) {
      return null;
    }
    const { $from } = this.innerView.state.selection;
    for (const node of [$from.nodeAfter, $from.nodeBefore]) {
      const mark = node?.marks.find((candidate) => candidate.type.name === SPEAKER);
      if (mark) {
        return { title: String(mark.attrs.title), utteranceId: String(mark.attrs.utterance) };
      }
    }
    return null;
  }

  /** The text of every span carrying *utteranceId*'s speaker mark, in document order, joined by spaces. */
  utteranceText(utteranceId: string): string {
    if (!this.innerView) {
      return "";
    }
    const ranges: string[] = [];
    let previousEnd = -1;
    this.innerView.state.doc.descendants((node, pos) => {
      const marked = node.isText && node.marks.some((mark) => mark.type.name === SPEAKER && mark.attrs.utterance === utteranceId);
      if (!marked) {
        return;
      }
      if (pos === previousEnd && ranges.length > 0) {
        ranges[ranges.length - 1] += node.text;
      } else {
        ranges.push(node.text ?? "");
      }
      previousEnd = pos + node.nodeSize;
    });
    return ranges.join(" ");
  }

  /**
   * Set — or, with a null *entry*, remove — the `data-speakers` entry for
   * *ordinal* on the paragraph with *paragraphId*, in one transaction.
   * An unknown paragraph answers false and changes nothing.
   */
  setSpeakerEntry(paragraphId: string, ordinal: number, entry: string | null): boolean {
    if (!this.innerView) {
      return false;
    }
    const target = paragraphSpans(this.innerView.state.doc).find((span) => span.node.attrs.id === paragraphId);
    if (!target) {
      return false;
    }
    const prefix = `${ordinal}:`;
    const current = target.node.attrs.speakers as string[];
    const first = current.findIndex((candidate) => candidate.startsWith(prefix));
    const entries = current.filter((candidate) => !candidate.startsWith(prefix));
    if (entry !== null) {
      entries.splice(first === -1 ? entries.length : first, 0, entry);
    }
    this.innerView.dispatch(this.innerView.state.tr.setNodeMarkup(target.pos, null, { ...target.node.attrs, speakers: entries }));
    return true;
  }

  /** The text the current selection spans, joined by spaces at paragraph bounds. */
  selectedText(): string {
    if (!this.innerView) {
      return "";
    }
    const { from, to } = this.innerView.state.selection;
    return this.innerView.state.doc.textBetween(from, to, " ");
  }

  /**
   * Select a paragraph's sentences — the whole paragraph with none named — as
   * if the mouse had dragged over them, scrolled into view.
   *
   * The paragraph is found by its id (the one carried in the canonical span);
   * the sentence indexes count the non-empty sentence runs, the same order the
   * wire format's sentences keep. One selection only, so the named sentences
   * become one span over all of them. An index past the paragraph's last
   * sentence selects that last one. Unknown paragraph, unmounted view, or a
   * paragraph with no sentences answer false and leave the selection alone.
   */
  /** Highlight every place the text names the character titled *title*, by any of their names; null clears it. */
  highlightMentionsOf(title: string | null): void {
    this.innerView?.dispatch(this.innerView.state.tr.setMeta(mentionHighlightKey, title));
  }

  /**
   * Mark the paragraphs that mention the character titled *title*, the chapter
   * list's Mentions filter, in this chapter and every chapter loaded after it;
   * null clears it.
   */
  highlightFilteredMentionsOf(title: string | null): void {
    this.filteredCharacter = title;
    this.applyFilteredMentions();
  }

  private filteredCharacter: string | null = null;

  /**
   * Mark the words the character titled *title* speaks, the chapter list's
   * Spoken filter, in this chapter and every chapter loaded after it; null
   * clears it.
   */
  highlightFilteredSpeechOf(title: string | null): void {
    this.filteredSpeaker = title;
    this.applyFilteredSpeech();
  }

  private filteredSpeaker: string | null = null;

  /**
   * Mark each utterance in *notes*, the chapter list's Voice filter, in this chapter and every chapter loaded
   * after it, with its note as the tooltip; null clears them. Editing a marked line takes its mark away,
   * because the note is about the words as they were.
   */
  markWaveringLines(notes: Map<string, string> | null): void {
    this.waveringLines = notes ?? new Map();
    this.applyWaveringLines();
  }

  private waveringLines = new Map<string, string>();

  private applyWaveringLines(): void {
    if (!this.innerView) {
      return;
    }
    const { state } = this.innerView;
    const marks: Decoration[] = [];
    state.doc.descendants((node, pos) => {
      const speaker = node.isText ? node.marks.find((mark) => mark.type.name === SPEAKER) : undefined;
      const message = speaker && this.waveringLines.get(String(speaker.attrs.utterance));
      if (message !== undefined) {
        const end = pos + node.nodeSize;
        const spec: NoteSpec = { text: textByPosition(state.doc, pos, end), message };
        marks.push(Decoration.inline(pos, end, { class: "wavering-line" }, spec));
      }
    });
    this.innerView.dispatch(state.tr.setMeta(waveringLinesKey, DecorationSet.create(state.doc, marks)));
  }

  /**
   * Mark the words matching the chapter list's Word filter, in this chapter
   * and every chapter loaded after it; null clears it.
   */
  highlightFilteredWords(words: string | null): void {
    this.filteredWords = words;
    this.applyFilteredWords();
  }

  private filteredWords: string | null = null;

  /** Mark what the editor's search looks for, in this text and any text set after it; null clears it. */
  highlightSearchWords(words: SearchQuery | null): void {
    this.searchWords = words;
    this.applySearchWords();
  }

  private searchWords: SearchQuery | null = null;

  private applySearchWords(): void {
    this.innerView?.dispatch(this.innerView.state.tr.setMeta(searchWordsKey, this.searchWords));
  }

  searchMatches(): WordRange[] {
    return this.innerView ? (searchWordsKey.getState(this.innerView.state)?.matches ?? []) : [];
  }

  caret(): number {
    return this.innerView?.state.selection.head ?? 0;
  }

  /** The caret's paragraph and how many characters of it come before the caret. */
  caretPlace(): CaretPlace {
    if (!this.innerView) {
      return { paragraphId: null, paragraphIndex: 0, offset: 0 };
    }
    const { doc, selection } = this.innerView.state;
    const spans = paragraphSpans(doc);
    const span = this.paragraphAt(spans, selection.head) ?? spans[0];
    return {
      paragraphId: (span.node.attrs.id as string | null | undefined) ?? null,
      paragraphIndex: span.index,
      offset: Math.max(0, selection.head - span.contentStart),
    };
  }

  /** Put the caret at *place*, in its paragraph found by id or else by its place in the chapter. */
  placeCaret(place: CaretPlace): void {
    if (!this.innerView) {
      return;
    }
    const { doc } = this.innerView.state;
    const spans = paragraphSpans(doc);
    const span =
      spans.find((candidate) => place.paragraphId !== null && candidate.node.attrs.id === place.paragraphId) ??
      spans[Math.min(place.paragraphIndex, spans.length - 1)];
    const pos = span.contentStart + Math.min(place.offset, span.node.content.size);
    this.innerView.dispatch(this.innerView.state.tr.setSelection(Selection.near(doc.resolve(pos))));
  }

  /** The top of the caret on screen, or null when it has no layout to measure. */
  caretTop(): number | null {
    return this.innerView === null ? null : screenTopOf(() => this.innerView!.coordsAtPos(this.innerView!.state.selection.head));
  }

  /** Say whether the start of *match* is inside *scroller*'s view. */
  isMatchOnScreen(match: WordRange, scroller: HTMLElement): boolean {
    const word = this.matchElement(match);
    if (word === null) {
      return false;
    }
    const wordBox = word.getBoundingClientRect();
    const scrollerBox = scroller.getBoundingClientRect();
    return wordBox.top >= scrollerBox.top && wordBox.top <= scrollerBox.bottom;
  }

  /** Put the caret at the start of *match*, scrolling it to the middle of *scroller* when it is out of sight. */
  goToMatch(match: WordRange, scroller: HTMLElement): void {
    if (!this.innerView) {
      return;
    }
    const { doc, tr } = this.innerView.state;
    this.innerView.dispatch(tr.setSelection(TextSelection.create(doc, match.from)));
    const word = this.matchElement(match);
    if (word !== null && !this.isMatchOnScreen(match, scroller) && typeof word.scrollIntoView === "function") {
      word.scrollIntoView({ block: "center" });
    }
  }

  /** The element around the first character of *match*. */
  private matchElement(match: WordRange): HTMLElement | null {
    const { node } = this.innerView!.domAtPos(match.from + 1, -1);
    return node instanceof HTMLElement ? node : node.parentElement;
  }

  private applyFilteredWords(): void {
    this.innerView?.dispatch(this.innerView.state.tr.setMeta(filteredWordsKey, this.filteredWords));
  }

  private applyFilteredSpeech(): void {
    this.innerView?.dispatch(this.innerView.state.tr.setMeta(filteredSpeechKey, this.filteredSpeaker));
  }

  private applyFilteredMentions(): void {
    this.markParagraphsMentioning(filteredMentionKey, this.filteredCharacter);
  }

  private markParagraphsMentioning(key: PluginKey<ReadonlySet<string>>, title: string | null): void {
    if (!this.innerView) {
      return;
    }
    const ids = new Set<string>();
    if (title !== null) {
      for (const [paragraphId, titles] of this.mentionsByParagraph) {
        if (titles.includes(title)) {
          ids.add(paragraphId);
        }
      }
    }
    this.innerView.dispatch(this.innerView.state.tr.setMeta(key, ids));
  }

  selectSentences(paragraphId: string, sentenceIndexes: number[] | null): boolean {
    if (!this.innerView) {
      return false;
    }
    const doc = this.innerView.state.doc;
    let paragraphPos: number | null = null;
    doc.forEach((node, offset) => {
      if (
        paragraphPos === null &&
        node.type.name === "paragraph" &&
        node.attrs.id === paragraphId
      ) {
        paragraphPos = offset;
      }
    });
    if (paragraphPos === null) {
      return false;
    }
    const paragraph = doc.nodeAt(paragraphPos);
    if (!paragraph) {
      return false;
    }
    const contentStart = paragraphPos + 1;
    let from = contentStart;
    let to = contentStart + paragraph.content.size;
    if (sentenceIndexes !== null && sentenceIndexes.length > 0) {
      const ranges = this.sentenceRanges(paragraph);
      if (ranges.length === 0) {
        return false;
      }
      const clamped = sentenceIndexes.map((index) =>
        ranges[Math.min(Math.max(index, 0), ranges.length - 1)],
      );
      from = contentStart + Math.min(...clamped.map((range) => range.from));
      to = contentStart + Math.max(...clamped.map((range) => range.to));
    }
    const tr = this.innerView.state.tr;
    tr.setSelection(TextSelection.create(doc, Math.min(from, to), Math.max(from, to)));
    this.innerView.dispatch(tr);
    // The selection highlight is drawn while the editor has focus; bring the
    // view back so the rectangle is on the screen the writer is looking at.
    this.innerView.focus();
    // ProseMirror's Own scrollIntoView stops at the nearest edge — the last
    // line when the paragraph hangs below — so the whole paragraph box is
    // scrolled in instead.
    const dom = this.innerView.nodeDOM(paragraphPos) as HTMLElement | null;
    if (dom && typeof dom.scrollIntoView === "function") {
      dom.scrollIntoView({ block: "nearest" });
    }
    return true;
  }

  /** The selection's ends, each named by its paragraph's id and offset into the paragraph. */
  selectionPoints(): { anchor: TextPoint; head: TextPoint } {
    if (!this.innerView) {
      return { anchor: { paragraph_id: null, offset: 0 }, head: { paragraph_id: null, offset: 0 } };
    }
    const { doc, selection } = this.innerView.state;
    return { anchor: pointAt(doc, selection.anchor), head: pointAt(doc, selection.head) };
  }

  /** Put the selection back at *anchor*..*head*; false, changing nothing, when a named paragraph is gone. */
  restoreSelection(anchor: TextPoint, head: TextPoint): boolean {
    if (!this.innerView) {
      return false;
    }
    const doc = this.innerView.state.doc;
    const anchorPos = posOf(doc, anchor);
    const headPos = posOf(doc, head);
    if (anchorPos === null || headPos === null) {
      return false;
    }
    this.innerView.dispatch(this.innerView.state.tr.setSelection(TextSelection.create(doc, anchorPos, headPos)));
    return true;
  }

  /** The paragraph at the top of *scroller*'s view, and how many pixels of it are scrolled past. */
  topParagraph(scroller: HTMLElement): { paragraph_id: string | null; pixels: number } {
    const top = scroller.getBoundingClientRect().top;
    let found: { paragraph_id: string | null; pixels: number } = { paragraph_id: null, pixels: 0 };
    this.forEachParagraphDom((id, dom) => {
      const box = dom.getBoundingClientRect();
      if (box.bottom > top) {
        found = { paragraph_id: id, pixels: Math.max(0, top - box.top) };
        return true;
      }
      return false;
    });
    return found;
  }

  /** Scroll *scroller* so *pixels* of paragraph *paragraphId* sit above its top; false when the paragraph is gone. */
  scrollToParagraph(scroller: HTMLElement, paragraphId: string, pixels: number): boolean {
    let scrolled = false;
    this.forEachParagraphDom((id, dom) => {
      if (id !== paragraphId) {
        return false;
      }
      const offset = dom.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
      scroller.scrollTop += offset + pixels;
      scrolled = true;
      return true;
    });
    return scrolled;
  }

  private forEachParagraphDom(visit: (id: string | null, dom: HTMLElement) => boolean): void {
    if (!this.innerView) {
      return;
    }
    const view = this.innerView;
    let stopped = false;
    view.state.doc.forEach((node, offset) => {
      if (stopped) {
        return;
      }
      const dom = view.nodeDOM(offset);
      if (dom instanceof HTMLElement) {
        stopped = visit((node.attrs.id as string | null) ?? null, dom);
      }
    });
  }

  destroy(): void {
    this.innerView?.destroy();
    this.innerView = null;
    this.element.replaceChildren();
  }
}
/** The top of what *measure* returns, or null where the DOM cannot measure text, as in a test's document. */
export function screenTopOf(measure: () => { top: number } | null): number | null {
  try {
    return measure()?.top ?? null;
  } catch {
    return null;
  }
}

/** A document position as its paragraph's id and offset, or as the whole-document position when the paragraph has no id. */
function pointAt(doc: Node, pos: number): TextPoint {
  let point: TextPoint = { paragraph_id: null, offset: pos };
  doc.forEach((node, offset) => {
    const contentStart = offset + 1;
    if (node.attrs.id && pos >= contentStart && pos <= contentStart + node.content.size) {
      point = { paragraph_id: node.attrs.id as string, offset: pos - contentStart };
    }
  });
  return point;
}

/** The document position of *point*, kept inside its paragraph; null when the paragraph is gone. */
function posOf(doc: Node, point: TextPoint): number | null {
  if (point.paragraph_id === null) {
    return Math.min(Math.max(point.offset, 1), doc.content.size - 1);
  }
  let pos: number | null = null;
  doc.forEach((node, offset) => {
    if (pos === null && node.attrs.id === point.paragraph_id) {
      pos = offset + 1 + Math.min(Math.max(point.offset, 0), node.content.size);
    }
  });
  return pos;
}
