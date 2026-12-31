export interface UserProfile {
  id: string;
  username: string;
  email: string;
  display_name: string;
  avatar_url: string;
}

export interface AuthConfig {
  login_required: boolean;
  /** Providers the backend is configured for. The editor offers none of them. */
  providers: string[];
}

/**
 * Who is signed in, and whether they still owe a password change.
 *
 * `passwordChangeRequired` decides whether the editor may load anything at all: while
 * it is true the server refuses every manuscript route, so it has to be known before
 * the first one is issued rather than discovered from a 403.
 */
export type TwoFactorMethod = "totp" | "email";

export interface Session {
  user: UserProfile;
  passwordChangeRequired: boolean;
  twoFactorEnabled: boolean;
  twoFactorMethod: TwoFactorMethod | null;
  /** Whether to offer the admin page. The server makes its own check on every request. */
  isAdmin: boolean;
  /** Seconds before the session cookie expires, when the server said. */
  sessionExpiresIn?: number;
}

export interface TwoFactorChallenge {
  twoFactorRequired: true;
  challenge: string;
  method: TwoFactorMethod;
  twoFactorEnabled: true;
  twoFactorMethod: TwoFactorMethod;
}

export type SignInResult = Session | TwoFactorChallenge;

export interface TwoFactorEnrollment {
  method: TwoFactorMethod;
  secret: string | null;
  provisioningUri: string | null;
}

export interface DocumentAttrs {
  id: string;
  title: string;
  author: string;
  /** Empty means no perspective has been chosen. */
  narrative_perspective: string;
  /** A model finds the characters and speakers of saved chapters with the after-hours AI work. */
  nightly_attribution: boolean;
  /** Saved chapters have their point of view analysed with the after-hours AI work. */
  nightly_pov_analysis: boolean;
  /** The book is indexed with the after-hours AI work, so that the assistant can find passages by meaning. */
  nightly_passage_index: boolean;
  /** The new and changed lines of analysed characters are scored with the after-hours AI work. */
  nightly_voice_analysis: boolean;
  /** The model may say how to fix the sentences that break the perspective. */
  pov_suggestions: boolean;
  dialogue_quotes: DialogueQuotes;
  /** The name in an exported file's running header; empty means the last word of the author. */
  header_name: string;
}

/** One selectable narrative perspective: a stable code and its label. */
export interface NarrativePerspective {
  code: string;
  label: string;
}

/** GET /api/documents/narrative-perspectives response. */
export interface NarrativePerspectivesResponse {
  perspectives: NarrativePerspective[];
}

export interface ChapterSummary {
  id: string;
  title: string;
  act: string;
  category?: "Chapter" | "Character";
}

export interface DocumentWire {
  attrs: DocumentAttrs;
  chapter_summaries: ChapterSummary[];
}

/** GET /api/documents/{id}/info response — statistics about a document. */
export interface DocumentInfoResponse {
  word_count: number;
}

export interface WordFrequencyEntry {
  text: string;
  count: number;
}

/** A character, or a name that belongs to no character, with the forms the text uses. */
export interface WordFrequencyName {
  name: string;
  count: number;
  character_id: string | null;
  forms: WordFrequencyEntry[];
}

/** The number of manuscript paragraphs a character is in: mentioned, speaking, or either. */
export interface CharacterPresence {
  character_id: string;
  title: string;
  paragraphs: number;
  mentioned: number;
  speaks: number;
}

/** GET /api/documents/{id}/word-frequency response; `phrases` holds the lists of one to five words, and
 * `close_repeats` counts the uses of a word that have another use within three paragraphs. */
export interface WordFrequencyResponse {
  names: WordFrequencyName[];
  phrases: WordFrequencyEntry[][];
  close_repeats: WordFrequencyEntry[];
  characters: CharacterPresence[];
}

export interface ChapterAttrs {
  id: string | null;
  title: string;
  act?: string;
  category?: "Chapter" | "Character";
  first_name?: string;
  surname?: string;
  age?: number | null;
  location?: string;
  gender?: "male" | "female" | null;
}

/** Who a character is, as `/api/chapters/{id}/character` reads and writes it. */
export interface CharacterAttributes {
  first_name: string;
  middle_names: string[];
  surname: string;
  nicknames: string[];
  age: number | null;
  location: string;
  gender: "male" | "female" | null;
}

export interface ChapterNodeAttrs {
  id: string | null;
  title: string;
  act: string;
  category?: "Chapter" | "Character";
}

export interface FormatMarkAttrs {
  style: "" | "italic" | "normal";
  weight: "" | "bold" | "normal";
  family: "" | "monospace" | "normal";
  size: string;
  decoration: "" | "underline" | "none";
}

export interface FormatMark {
  type: "format";
  attrs: FormatMarkAttrs;
}

export type Mark = FormatMark;

export interface TextNode {
  type: "text";
  text: string;
  marks?: Mark[];
}

export interface SentenceNode {
  type: "sentence";
  attrs: { id: string | null };
  content: TextNode[];
}

export interface ParagraphLayout {
  kind: "normal" | "quoted";
  variant: "" | "reading" | "writing";
}

export interface ParagraphNode {
  type: "paragraph";
  attrs: { id: string | null; layout?: ParagraphLayout };
  content: SentenceNode[];
}

export interface ChapterNode {
  type: "chapter";
  attrs: ChapterNodeAttrs;
  content: ParagraphNode[];
}

export interface ChapterListRow {
  id: string;
  title: string;
  act: string;
  index: number;
  category?: "Chapter" | "Character";
  /** The chapter's POV character's title, when one is set. */
  pov?: string | null;
  /** The chapter's POV character chapter's id; empty when no POV is set. */
  pov_id?: string;
  /** The chapter's words, not counting punctuation or the contraction pieces spaCy splits off. */
  word_count?: number;
  /** The ids of the character chapters this chapter's mentions rollup names. */
  mentions?: string[];
  /** The ids of the characters chosen as the speaker of at least one of this chapter's quotes. */
  spoken?: string[];
  /** A character chapter's names, which the editor's search recognises; empty for a manuscript chapter. */
  first_name?: string;
  surname?: string;
  nicknames?: string[];
}

export interface ChapterRelations {
  document_id: string;
  after_chapter_id?: string | null;
}

export interface ChapterImportSummaryWire {
  created: boolean;
  changed: number;
  added: number;
  deleted: number;
}

/**
 * What importing one chapter file persisted, as POST /api/import reports it.
 *
 * Not to be confused with ChapterImportSummaryWire above, which is the chapter
 * save summary and carries only counts: a caller that uploaded a directory has
 * to learn which chapters now exist and what they are called, so this adds
 * identity and category. Mirrors ImportSummaryWire in the server's
 * controllers/schemas/imports.py.
 */
export interface ImportSummaryWire {
  chapter_id: string;
  title: string;
  category: string;
  created: boolean;
  changed: number;
  added: number;
  deleted: number;
}

/** POST /api/import response — one summary per imported chapter file. */
export interface ImportResponse {
  imports: ImportSummaryWire[];
}

/** POST /api/ai/chat response — the model's reply to the editor's prompt. */
export interface ChatResponse {
  reply: string;
}

/** The answer to setting a chapter's point-of-view character. */
export interface PovResponse {
  applied: boolean;
  pov: { id: string; title: string } | null;
  warning: string | null;
  suggestion?: string | null;
}

/** One chapter whose title a renumber changed. */
export interface ChapterRename {
  id: string;
  old_title: string;
  new_title: string;
}

export interface RenumberResponse {
  status: Status;
  renames: ChapterRename[];
}

export interface DocumentContentResponse {
  content: string;
  summary: ChapterImportSummaryWire | null;
  warnings?: string[];
}

/** GET /api/documents/{id}/mentions response: paragraph id → character-chapter ids. */
export interface DocumentMentionsResponse {
  mentions: Record<string, string[]>;
}

/** A paragraph of another chapter that deals with the same thing, and the start of its text. */
export interface RelatedParagraph {
  chapter_id: string;
  chapter_title: string;
  paragraph_id: string;
  quote: string;
}

/** GET /api/documents/{id}/related-paragraphs response. Every paragraph of the passage has the same answer. */
export interface RelatedParagraphsResponse {
  indexed: boolean;
  passage_paragraph_ids: string[];
  related: RelatedParagraph[];
}

export interface Status {
  code: string;
  message: string;
}

export interface MutationResponse {
  status: Status;
  notifications?: Array<Record<string, unknown>> | null;
}

/** The sentence being edited, as offsets into the paragraph text. */
export interface ProofreadingFocus {
  start: number;
  end: number;
}

/** POST /api/check body: one paragraph and the sentence holding the cursor. */
export interface ProofreadingCheckRequest {
  text: string;
  language?: string;
  document_id?: string;
  paragraph_id?: string;
  focus?: ProofreadingFocus;
}

/** A paired quote fix: the flagged quote and its partner, each corrected. */
export interface ProofreadingQuotePair {
  replacement: string;
  partner_start: number;
  partner_end: number;
  partner_replacement: string;
}

/** One proofreading finding, with paragraph-relative offsets. */
export interface ProofreadingDiagnostic {
  rule_id: string;
  category: string;
  severity: string;
  message: string;
  start: number;
  end: number;
  replacements: string[];
  pair?: ProofreadingQuotePair | null;
  in_focus: boolean;
}

/** POST /api/check response — every diagnostic for the requested paragraph. */
export interface ProofreadingCheckResponse {
  language: string;
  diagnostics: ProofreadingDiagnostic[];
}

/** A word worth a second look, with paragraph-relative offsets. */
export interface WordNote {
  kind: string;
  start: number;
  end: number;
  message: string;
}

/** POST /api/word-notes response — each requested paragraph's notes, in order. */
export interface WordNotesResponse {
  paragraphs: WordNote[][];
}

/** A break of the document's narrative perspective, with paragraph-relative offsets. */
export interface PovProblem {
  start: number;
  end: number;
  problem: string;
  explanation: string;
  /** The writer chose to leave the sentence as it is. */
  ignored: boolean;
  /** How to fix it; empty unless the document asks for suggestions. */
  suggestion?: string;
}

/** POST /api/ai/analyse-pov response — each requested paragraph's problems, in order. */
export interface PovAnalysisResponse {
  paragraphs: PovProblem[][];
}

/** Whether a paragraph's text as it stands was judged, and the problems to show in it. */
export interface KnownPov {
  analysed: boolean;
  problems: PovProblem[];
}

/** POST /api/ai/pov-results response — what is known of each requested paragraph, in order. */
export interface PovResultsResponse {
  paragraphs: KnownPov[];
}

/** GET /api/check/languages response — the checker's selectable languages. */
export interface ProofreadingLanguage {
  code: string;
  label: string;
}

export interface ProofreadingLanguagesResponse {
  languages: ProofreadingLanguage[];
  default: string;
}

/** GET / PUT /api/documents/{id}/glossary response. */
export interface GlossaryResponse {
  words: string[];
}

/** A value the chapter list can show in the parentheses after a chapter's title. */
export type ChapterListField = "pov" | "word_count" | "percentage";

/** A font the writer can choose for WYSIWYG text. */
export type EditorFont =
  | "courier"
  | "andrea-typed"
  | "victoria"
  | "splendid"
  | "monospace"
  | "jmh-typewriter"
  | "alte-haas-grotesk"
  | "liberation-sans"
  | "latin-modern-sans";

export interface AppState {
  last_document_id: string | null;
  panel_widths: Record<string, number> | null;
  edit_mode: string | null;
  /** The fields the chapter list shows; null until the user first chooses. */
  chapter_list_fields: ChapterListField[] | null;
  /** Whether the writer has enabled raw markdown mode in Settings; null until the first choice. */
  raw_markdown_enabled?: boolean | null;
  /** The HH:MM time the writer's waiting AI work may start each day; null for the default. */
  after_hours_start?: string | null;
  /** The IANA time zone after_hours_start is read in, as the editor last reported it. */
  time_zone?: string | null;
  /** The font WYSIWYG text is shown in; null for the default. */
  editor_font?: EditorFont | null;
  /** The size of the editor's text in pixels; null for the default. */
  editor_font_size?: number | null;
  /** The kind of quote a new document puts its dialogue in; null for the default. */
  dialogue_quotes?: DialogueQuotes | null;
}

/** The kind of quote a document puts its dialogue in. */
export type DialogueQuotes = "double" | "single";

export interface AppStatePatch {
  last_document_id?: string | null;
  panel_widths?: Record<string, number> | null;
  edit_mode?: string | null;
  chapter_list_fields?: ChapterListField[] | null;
  raw_markdown_enabled?: boolean | null;
  after_hours_start?: string | null;
  time_zone?: string | null;
  editor_font?: EditorFont | null;
  editor_font_size?: number | null;
  dialogue_quotes?: DialogueQuotes | null;
}
/** One speaker verdict on a quote, as the speaker dialog shows it. */
export interface UtteranceVerdict {
  character_id: string;
  title: string | null;
  method: string;
  confidence: number;
  reference?: string;
  overrides_manual?: boolean;
  reason?: string;
  /** The writer says somebody unknown speaks the quote, rather than that it is not dialogue. */
  speaker_unknown?: boolean;
}

/** One quote's speaker record, from `GET /api/utterances/{utterance_id}`. */
export interface UtteranceRecordResponse {
  id: string;
  paragraph_id: string;
  ordinal: number;
  text: string;
  text_hash: string;
  speaker: UtteranceVerdict | null;
  superseded_manual: { character_id: string; title: string | null } | null;
  other_verdicts: UtteranceVerdict[];
  disputed: boolean;
  dispute_reason: string | null;
}

export type UsageGrouping = "account" | "purpose" | "model" | "tier" | "hour" | "day" | "month";

export interface UsageFilters {
  accounts: { id: string; username: string; deleted: boolean }[];
  purposes: string[];
}

export interface UsageQuery {
  start: Date;
  end: Date;
  /** Empty means every account. */
  accountIds: string[];
  /** Empty means every purpose. */
  purposes: string[];
  groupBy: UsageGrouping[];
  timeZone: string;
}

/** The counts of a group of calls; `calls` includes the timed-out ones, which add no tokens. */
export interface UsageCounts {
  calls: number;
  timed_out: number;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
}

/** One group's counts. A field the report is not grouped by is null, and so is an erased account's `username`. */
export interface UsageRow extends UsageCounts {
  time: string | null;
  account_id: string | null;
  username: string | null;
  purpose: string | null;
  model: string | null;
  service_tier: string | null;
}

export interface UsageReport {
  rows: UsageRow[];
  total: UsageCounts;
}

/** A line that does not sound like its speaker, and a sentence that says how. */
export interface WaveringLine {
  utterance_id: string;
  chapter_id: string;
  paragraph_id: string;
  text: string;
  note: string;
}

/** How one analysed character speaks. */
export interface CharacterVoice {
  character_id: string;
  title: string;
  description: string;
  analysed_at: string;
  /** The character's lines that are new or were edited since they were last scored. */
  unscored_lines: number;
  wavering: WaveringLine[];
}

/** How many lines of a voice analysis have been dealt with; `none` when the server knows of no analysis. */
export interface VoiceAnalysisProgress {
  state: "running" | "finished" | "failed" | "none";
  done: number;
  total: number;
}
