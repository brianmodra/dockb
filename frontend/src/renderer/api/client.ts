import type {
  ContactDetails,
  ExportHeading,
  ExportRequest,
  ExportTemplate,
  ExportTemplatesResponse,
  TemplateSettings,
} from "./exportTypes";
import { request, requestFile, type NamedFile } from "./http";
import type {
  CharacterVoice,
  VoiceAnalysisProgress,
  AppState,
  AppStatePatch,
  AuthConfig,
  ChapterAttrs,
  ChapterListRow,
  ChapterNode,
  ChapterRelations,
  ChatResponse,
  DialogueQuotes,
  DocumentAttrs,
  DocumentContentResponse,
  DocumentInfoResponse,
  DocumentMentionsResponse,
  RelatedParagraphsResponse,
  DocumentWire,
  GlossaryResponse,
  ImportResponse,
  MutationResponse,
  NarrativePerspectivesResponse,
  CharacterAttributes,
  PovAnalysisResponse,
  PovResponse,
  PovResultsResponse,
  ProofreadingCheckRequest,
  ProofreadingCheckResponse,
  ProofreadingLanguagesResponse,
  WordNotesResponse,
  RenumberResponse,
  Session,
  SignInResult,
  TwoFactorEnrollment,
  TwoFactorMethod,
  UsageFilters,
  UsageQuery,
  UsageReport,
  UserProfile,
  UtteranceRecordResponse,
  WordFrequencyResponse,
} from "./types";

export interface UpdateChapterData {
  id?: string | null;
  title?: string;
  act?: string;
}

export interface CreateDocumentData {
  id: string;
  title: string;
  author: string;
}

/**
 * The multipart filename for one picked file: the document directory, then the
 * file's path within it.
 *
 * webkitRelativePath already starts with the picked directory's name, so a path
 * that carries it is sent as-is instead of repeating it; a bare path inside the
 * directory gets the name prepended. A picked file's relative path is
 * renderer-supplied, and this is what becomes the name the server stages the file
 * under, so a path that is empty, absolute, or climbing out of the document is
 * refused here rather than sent for the server to refuse. The server checks the
 * same thing independently; this is the earlier of the two.
 */
function partName(directoryName: string, relativePath: string): string {
  const name = directoryName.trim();
  if (name === "") {
    throw new Error("Import needs the document directory name");
  }
  const path = String(relativePath ?? "");
  if (path.includes("\\") || /^[a-zA-Z]:/.test(path) || /^[\\/]/.test(path)) {
    throw new Error(badPath(path));
  }
  for (const char of path) {
    const code = char.codePointAt(0) ?? 0;
    if (code < 32 || code === 127) {
      throw new Error(badPath(path));
    }
  }
  for (const segment of path.split("/")) {
    if (segment === "" || segment === "." || segment === "..") {
      throw new Error(badPath(path));
    }
  }
  if (path === name || path.startsWith(`${name}/`)) {
    return path;
  }
  return `${name}/${path}`;
}

function badPath(path: string): string {
  return `Import needs a relative path within the document directory, got "${path}"`;
}

export interface UpdateDocumentData {
  title: string;
  author: string;
  narrative_perspective?: string;
  nightly_attribution?: boolean;
  nightly_pov_analysis?: boolean;
  nightly_passage_index?: boolean;
  nightly_voice_analysis?: boolean;
  pov_suggestions?: boolean;
  dialogue_quotes?: DialogueQuotes;
  header_name?: string;
}

export class ApiClient {
  constructor(private readonly base: string = "/api") {}

  private url(path: string): string {
    return `${this.base}${path}`;
  }

  async listDocuments(): Promise<DocumentWire[]> {
    return request<DocumentWire[]>(this.url("/documents"));
  }

  /** Return the fixed narrative-perspective vocabulary the editor offers. */
  async getNarrativePerspectives(): Promise<NarrativePerspectivesResponse> {
    return request<NarrativePerspectivesResponse>(this.url("/documents/narrative-perspectives"));
  }

  async getDocument(documentId: string): Promise<DocumentWire> {
    return request<DocumentWire>(this.url(`/documents/${encodeURIComponent(documentId)}`));
  }

  /** Return just a document's attrs (no chapter summaries / hierarchy load). */
  async getDocumentAttrs(documentId: string): Promise<DocumentAttrs> {
    return request<DocumentAttrs>(this.url(`/documents/${encodeURIComponent(documentId)}/attrs`));
  }

  /** Return statistics about a document (currently its word count). */
  async getDocumentInfo(documentId: string): Promise<DocumentInfoResponse> {
    return request<DocumentInfoResponse>(this.url(`/documents/${encodeURIComponent(documentId)}/info`));
  }

  async getWordFrequency(documentId: string): Promise<WordFrequencyResponse> {
    return request<WordFrequencyResponse>(this.url(`/documents/${encodeURIComponent(documentId)}/word-frequency`));
  }

  async createDocument(data: CreateDocumentData): Promise<MutationResponse> {
    return request<MutationResponse>(this.url("/documents"), {
      method: "POST",
      body: JSON.stringify({ attrs: data }),
    });
  }

  async updateDocument(documentId: string, data: UpdateDocumentData): Promise<MutationResponse> {
    return request<MutationResponse>(this.url(`/documents/${encodeURIComponent(documentId)}`), {
      method: "PUT",
      body: JSON.stringify({ attrs: data }),
    });
  }

  async deleteDocument(documentId: string): Promise<MutationResponse> {
    return request<MutationResponse>(this.url(`/documents/${encodeURIComponent(documentId)}`), {
      method: "DELETE",
    });
  }

  /** Post the editor's prompt for the model; the backend holds the OpenAI key. */
  async sendPrompt(prompt: string, documentId?: string | null): Promise<ChatResponse> {
    return request<ChatResponse>(this.url("/ai/chat"), {
      method: "POST",
      body: JSON.stringify({ prompt, ...(documentId ? { document_id: documentId } : {}) }),
    });
  }

  /** Check one paragraph; *signal* lets a newer check abort a stale one. */
  async checkText(
    body: ProofreadingCheckRequest,
    signal?: AbortSignal,
  ): Promise<ProofreadingCheckResponse> {
    return request<ProofreadingCheckResponse>(this.url("/check"), {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    });
  }

  /** Find the words in *paragraphs* that the editor marks for a second look. */
  async getWordNotes(paragraphs: string[], language: string): Promise<WordNotesResponse> {
    return request<WordNotesResponse>(this.url("/word-notes"), {
      method: "POST",
      body: JSON.stringify({ paragraphs, language }),
    });
  }

  /** Find where *paragraphs* break the document's narrative perspective; *preceding* is only context for the first. */
  /** Ask where *paragraphs* break the narrative perspective; *sceneStarts* are the positions of those just after a scene break. */
  async analysePov(chapterId: string, paragraphs: string[], preceding: string, sceneStarts: number[] = []): Promise<PovAnalysisResponse> {
    return request<PovAnalysisResponse>(this.url("/ai/analyse-pov"), {
      method: "POST",
      body: JSON.stringify({ chapter_id: chapterId, paragraphs, preceding, scene_starts: sceneStarts }),
    });
  }

  /** Start analysing how a character speaks, or every character with none named. */
  async startVoiceAnalysis(documentId: string, characterId: string | null): Promise<void> {
    await request<{ started: boolean }>(this.url(`/documents/${encodeURIComponent(documentId)}/voice-analysis`), {
      method: "POST",
      body: JSON.stringify({ character_id: characterId }),
    });
  }

  async getVoiceAnalysisProgress(documentId: string): Promise<VoiceAnalysisProgress> {
    return request<VoiceAnalysisProgress>(this.url(`/documents/${encodeURIComponent(documentId)}/voice-analysis`));
  }

  /** The voices of the characters analysed so far, or of the one named; empty when that one never was. */
  async getVoices(documentId: string, characterId: string | null): Promise<CharacterVoice[]> {
    const query = characterId === null ? "" : `?character_id=${encodeURIComponent(characterId)}`;
    const response = await request<{ voices: CharacterVoice[] }>(
      this.url(`/documents/${encodeURIComponent(documentId)}/voices${query}`),
    );
    return response.voices;
  }

  /** Ignore the point-of-view problems of *sentence* in a chapter, or stop ignoring them. */
  async setPovSentenceIgnored(chapterId: string, sentence: string, ignored: boolean): Promise<{ ignored: boolean }> {
    return request<{ ignored: boolean }>(this.url("/ai/ignored-pov-sentences"), {
      method: "PUT",
      body: JSON.stringify({ chapter_id: chapterId, sentence, ignored }),
    });
  }

  /** What earlier point-of-view analyses say of a chapter's *paragraphs*, which must be all of them. */
  async getPovResults(chapterId: string, paragraphs: string[]): Promise<PovResultsResponse> {
    return request<PovResultsResponse>(this.url("/ai/pov-results"), {
      method: "POST",
      body: JSON.stringify({ chapter_id: chapterId, paragraphs }),
    });
  }

  /** Return the proofreading languages the backend accepts. */
  async getProofreadingLanguages(): Promise<ProofreadingLanguagesResponse> {
    return request<ProofreadingLanguagesResponse>(this.url("/check/languages"));
  }

  /** Store the signed-in writer's chosen proofreading language. */
  async setProofreadingLanguage(language: string): Promise<ProofreadingLanguagesResponse> {
    return request<ProofreadingLanguagesResponse>(this.url("/check/language"), {
      method: "PUT",
      body: JSON.stringify({ language }),
    });
  }

  /** Return this document's stored accepted words. */
  async getGlossary(documentId: string): Promise<GlossaryResponse> {
    return request<GlossaryResponse>(this.url(`/documents/${encodeURIComponent(documentId)}/glossary`));
  }

  /** Add one word to this document's accepted words. */
  async postGlossary(documentId: string, word: string): Promise<GlossaryResponse> {
    return request<GlossaryResponse>(this.url(`/documents/${encodeURIComponent(documentId)}/glossary`), {
      method: "POST",
      body: JSON.stringify({ word }),
    });
  }

  /** Remove one word from this document's accepted words. */
  async deleteGlossary(documentId: string, word: string): Promise<GlossaryResponse> {
    return request<GlossaryResponse>(
      this.url(`/documents/${encodeURIComponent(documentId)}/glossary/${encodeURIComponent(word)}`),
      { method: "DELETE" },
    );
  }

  /** The export templates the writer can use; with *documentId*, also which one that document last used. */
  async listExportTemplates(documentId?: string): Promise<ExportTemplatesResponse> {
    const query = documentId === undefined ? "" : `?document_id=${encodeURIComponent(documentId)}`;
    return request<ExportTemplatesResponse>(this.url(`/export/templates${query}`));
  }

  async createExportTemplate(name: string, settings: TemplateSettings): Promise<ExportTemplate> {
    return request<ExportTemplate>(this.url("/export/templates"), {
      method: "POST",
      body: JSON.stringify({ name, settings }),
    });
  }

  async updateExportTemplate(templateId: string, name: string, settings: TemplateSettings): Promise<ExportTemplate> {
    return request<ExportTemplate>(this.url(`/export/templates/${encodeURIComponent(templateId)}`), {
      method: "PUT",
      body: JSON.stringify({ name, settings }),
    });
  }

  async deleteExportTemplate(templateId: string): Promise<void> {
    await request<void>(this.url(`/export/templates/${encodeURIComponent(templateId)}`), { method: "DELETE" });
  }

  async getContactDetails(): Promise<ContactDetails> {
    return request<ContactDetails>(this.url("/export/contact"));
  }

  async setContactDetails(contact: ContactDetails): Promise<ContactDetails> {
    return request<ContactDetails>(this.url("/export/contact"), { method: "PUT", body: JSON.stringify(contact) });
  }

  /** The heading each chapter would get with a template, in document order. */
  async listExportHeadings(documentId: string, templateId: string): Promise<ExportHeading[]> {
    const response = await request<{ headings: ExportHeading[] }>(
      this.url(`/documents/${encodeURIComponent(documentId)}/export/headings`),
      { method: "POST", body: JSON.stringify({ template_id: templateId }) },
    );
    return response.headings;
  }

  async exportDocument(documentId: string, body: ExportRequest): Promise<NamedFile> {
    return requestFile(this.url(`/documents/${encodeURIComponent(documentId)}/export`), {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  /** Record the template a saved file was made with, so that the next export starts with it. */
  async rememberExportTemplate(documentId: string, templateId: string): Promise<void> {
    await request<void>(this.url(`/documents/${encodeURIComponent(documentId)}/export/last-template`), {
      method: "PUT",
      body: JSON.stringify({ template_id: templateId }),
    });
  }

  /** A `.docx` of one chapter in the look of unsaved *settings*, or of the title page when *chapterId* is null. */
  async previewExportTemplate(documentId: string, settings: TemplateSettings, chapterId: string | null): Promise<Blob> {
    const file = await requestFile(this.url(`/documents/${encodeURIComponent(documentId)}/export/template-preview`), {
      method: "POST",
      body: JSON.stringify({ settings, chapter_id: chapterId }),
    });
    return file.content;
  }

  async listChapters(documentId: string): Promise<ChapterListRow[]> {
    return request<ChapterListRow[]>(
      this.url(`/chapters?document=${encodeURIComponent(documentId)}`),
    );
  }

  async createChapter(attrs: ChapterAttrs, relations: ChapterRelations): Promise<MutationResponse> {
    return request<MutationResponse>(this.url("/chapters"), {
      method: "POST",
      body: JSON.stringify({ attrs, relations }),
    });
  }

  async getChapter(chapterId: string): Promise<ChapterNode> {
    return request<ChapterNode>(this.url(`/chapters/${encodeURIComponent(chapterId)}`));
  }

  async getChapterDocument(
    chapterId: string,
    options: { readonly?: boolean } = {},
  ): Promise<DocumentContentResponse> {
    const query = options.readonly ? "?readonly=1" : "";
    return request<DocumentContentResponse>(
      this.url(`/chapters/${encodeURIComponent(chapterId)}/document${query}`),
    );
  }

  /** Return the document's paragraph → mentioned-character-chapter map. */
  async getDocumentMentions(documentId: string): Promise<DocumentMentionsResponse> {
    return request<DocumentMentionsResponse>(
      this.url(`/documents/${encodeURIComponent(documentId)}/mentions`),
    );
  }

  /** Return the paragraphs of other chapters that deal with the same thing as one paragraph. */
  async getRelatedParagraphs(documentId: string, chapterId: string, paragraphId: string): Promise<RelatedParagraphsResponse> {
    const query = new URLSearchParams({ chapter_id: chapterId, paragraph_id: paragraphId });
    return request<RelatedParagraphsResponse>(this.url(`/documents/${encodeURIComponent(documentId)}/related-paragraphs?${query}`));
  }

  async saveChapterDocument(chapterId: string, content: string): Promise<DocumentContentResponse> {
    return request<DocumentContentResponse>(
      this.url(`/chapters/${encodeURIComponent(chapterId)}/document`),
      {
        method: "PUT",
        body: JSON.stringify({ content }),
      },
    );
  }

  /** Judge a chapter's mentions and speakers afresh; `complete` says whether the model judged every paragraph. */
  async analyseChapter(chapterId: string): Promise<{ complete: boolean }> {
    return request<{ complete: boolean }>(this.url(`/chapters/${encodeURIComponent(chapterId)}/analyse`), { method: "POST" });
  }

  async reorderChapter(chapterId: string, afterChapterId: string | null): Promise<MutationResponse> {
    return request<MutationResponse>(
      this.url(`/chapters/${encodeURIComponent(chapterId)}/reorder`),
      {
        method: "POST",
        body: JSON.stringify({ after_chapter_id: afterChapterId }),
      },
    );
  }

  /** Return one quote's speaker record: who speaks it, how that was decided, and the evidence beside it. */
  async getUtterance(utteranceId: string): Promise<UtteranceRecordResponse> {
    return request<UtteranceRecordResponse>(this.url(`/utterances/${encodeURIComponent(utteranceId)}`));
  }

  /** Return the records of the quotes that start in one paragraph, in reading order. */
  async listParagraphUtterances(paragraphId: string): Promise<UtteranceRecordResponse[]> {
    const response = await request<{ utterances: UtteranceRecordResponse[] }>(
      this.url(`/utterances?paragraph_id=${encodeURIComponent(paragraphId)}`),
    );
    return response.utterances;
  }

  /** Return the character *name* matches in the document, the way a POV name matches; null when none does. */
  /** The ids of the document's manuscript chapters containing *words*, for the chapter list's Word filter. */
  async matchWords(documentId: string, words: string): Promise<string[]> {
    const response = await request<{ chapter_ids: string[] }>(
      this.url(
        `/chapters/word-match?document=${encodeURIComponent(documentId)}&words=${encodeURIComponent(words)}`,
      ),
    );
    return response.chapter_ids;
  }

  async matchCharacter(documentId: string, name: string): Promise<{ id: string; title: string } | null> {
    const response = await request<{ character: { id: string; title: string } | null }>(
      this.url(
        `/documents/${encodeURIComponent(documentId)}/characters/match?name=${encodeURIComponent(name)}`,
      ),
    );
    return response.character;
  }

  /**
   * Set, suggest, or clear a chapter's point-of-view character.
   *
   * An empty name clears. A name that matches nothing — or only part of a
   * character's name — is not applied: `applied` is false and `warning` says
   * why (`suggestion` carries the character's title, when one is near).
   */
  async setPov(chapterId: string, name: string): Promise<PovResponse> {
    return request<PovResponse>(this.url(`/chapters/${encodeURIComponent(chapterId)}/pov`), {
      method: "POST",
      body: JSON.stringify({ name }),
    });
  }

  /**
   * Renumber every act chapter of a document, from `start` (1 unless told
   * otherwise), in display order.
   *
   * Returns one entry per chapter whose title changed, so the caller can say
   * what happened; an empty list means the numbering was already right.
   */
  async renumberChapters(documentId: string, options: { start?: number } = {}): Promise<RenumberResponse> {
    return request<RenumberResponse>(this.url("/chapters/renumber"), {
      method: "POST",
      body: JSON.stringify({ document_id: documentId, start: options.start ?? 1 }),
    });
  }

  async getCharacterAttributes(chapterId: string): Promise<CharacterAttributes> {
    return request<CharacterAttributes>(this.url(`/chapters/${encodeURIComponent(chapterId)}/character`));
  }

  /** Replace who the character is; answers the chapter's canonical text. */
  async saveCharacterAttributes(chapterId: string, attributes: CharacterAttributes): Promise<{ content: string }> {
    return request<{ content: string }>(this.url(`/chapters/${encodeURIComponent(chapterId)}/character`), {
      method: "PUT",
      body: JSON.stringify(attributes),
    });
  }

  async updateChapter(chapterId: string, attrs: UpdateChapterData): Promise<MutationResponse> {
    return request<MutationResponse>(this.url(`/chapters/${encodeURIComponent(chapterId)}`), {
      method: "PUT",
      body: JSON.stringify({ attrs }),
    });
  }

  async deleteChapter(chapterId: string): Promise<MutationResponse> {
    return request<MutationResponse>(this.url(`/chapters/${encodeURIComponent(chapterId)}`), {
      method: "DELETE",
    });
  }

  async getAppState(): Promise<AppState> {
    return request<AppState>(this.url("/app/state"));
  }

  async putAppState(state: AppStatePatch): Promise<AppState> {
    return request<AppState>(this.url("/app/state"), {
      method: "PUT",
      body: JSON.stringify(state),
    });
  }

  async getMe(): Promise<Session> {
    const response = await request<{
      user: UserProfile;
      password_change_required: boolean;
      two_factor_enabled: boolean;
      two_factor_method: TwoFactorMethod | null;
      is_admin: boolean;
      session_expires_in?: number;
    }>(this.url("/auth/me"));
    return {
      user: response.user,
      passwordChangeRequired: response.password_change_required,
      twoFactorEnabled: response.two_factor_enabled,
      twoFactorMethod: response.two_factor_method,
      isAdmin: response.is_admin,
      sessionExpiresIn: response.session_expires_in,
    };
  }

  async getUsageFilters(): Promise<UsageFilters> {
    return request<UsageFilters>(this.url("/admin/usage/filters"));
  }

  async getUsageReport(query: UsageQuery): Promise<UsageReport> {
    const parameters = new URLSearchParams({
      start: query.start.toISOString(),
      end: query.end.toISOString(),
      time_zone: query.timeZone,
    });
    query.accountIds.forEach((id) => parameters.append("account_id", id));
    query.purposes.forEach((purpose) => parameters.append("purpose", purpose));
    query.groupBy.forEach((grouping) => parameters.append("group_by", grouping));
    return request<UsageReport>(this.url(`/admin/usage?${parameters}`));
  }

  /** Swap the session cookie for a fresh one, and answer its lifetime in seconds. */
  async refreshSession(): Promise<number> {
    const response = await request<{ session_expires_in: number }>(this.url("/auth/refresh"), {
      method: "POST",
    });
    return response.session_expires_in;
  }

  async loginWithPassword(username: string, password: string): Promise<SignInResult> {
    const response = await request<{
      user?: UserProfile;
      password_change_required?: boolean;
      two_factor_enabled?: boolean;
      two_factor_method?: TwoFactorMethod | null;
      is_admin?: boolean;
      two_factor_required?: boolean;
      challenge?: string;
      method?: TwoFactorMethod;
    }>(this.url("/auth/login/password"), {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    if (response.two_factor_required) {
      return {
        twoFactorRequired: true,
        challenge: response.challenge ?? "",
        method: response.method ?? "totp",
        twoFactorEnabled: true,
        twoFactorMethod: response.method ?? "totp",
      };
    }
    return {
      user: response.user!,
      passwordChangeRequired: response.password_change_required ?? false,
      twoFactorEnabled: response.two_factor_enabled ?? false,
      twoFactorMethod: response.two_factor_method ?? null,
      isAdmin: response.is_admin ?? false,
    };
  }

  async verifyTwoFactor(challenge: string, code: string): Promise<Session> {
    const response = await request<{
      user: UserProfile;
      password_change_required: boolean;
      two_factor_enabled: boolean;
      two_factor_method: TwoFactorMethod | null;
      is_admin: boolean;
    }>(this.url("/auth/2fa/verify"), {
      method: "POST",
      body: JSON.stringify({ challenge, code }),
    });
    return {
      user: response.user,
      passwordChangeRequired: response.password_change_required,
      twoFactorEnabled: response.two_factor_enabled,
      twoFactorMethod: response.two_factor_method,
      isAdmin: response.is_admin,
    };
  }

  async requestPasswordReset(email: string): Promise<void> {
    await request(this.url("/auth/password-reset/request"), {
      method: "POST",
      body: JSON.stringify({ email }),
    });
  }

  async confirmPasswordReset(token: string, newPassword: string): Promise<void> {
    await request(this.url("/auth/password-reset/confirm"), {
      method: "POST",
      body: JSON.stringify({ token, new_password: newPassword }),
    });
  }

  async beginTwoFactorEnrollment(method: TwoFactorMethod): Promise<TwoFactorEnrollment> {
    const response = await request<{
      method: TwoFactorMethod;
      secret: string | null;
      provisioning_uri: string | null;
    }>(this.url("/auth/2fa/enroll"), {
      method: "POST",
      body: JSON.stringify({ method }),
    });
    return {
      method: response.method,
      secret: response.secret,
      provisioningUri: response.provisioning_uri,
    };
  }

  async confirmTwoFactorEnrollment(method: TwoFactorMethod, code: string): Promise<void> {
    await request(this.url("/auth/2fa/confirm"), {
      method: "POST",
      body: JSON.stringify({ method, code }),
    });
  }

  /** Removes the account's two-factor method; *code* must be a current one for it. */
  async disableTwoFactor(code: string): Promise<void> {
    await request(this.url("/auth/2fa/disable"), {
      method: "POST",
      body: JSON.stringify({ code }),
    });
  }

  async resendEmailOtp(): Promise<void> {
    await request(this.url("/auth/2fa/resend"), { method: "POST" });
  }

  /** Returns nothing useful: the response is always `{status: "ok", signed_out: true}`. */
  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    await request(this.url("/auth/change-password"), {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
  }

  async logout(): Promise<void> {
    await request(this.url("/auth/logout"), { method: "POST" });
  }

  async getAuthConfig(): Promise<AuthConfig> {
    return request<AuthConfig>(this.url("/auth/config"));
  }

  /**
   * Import a document directory as multipart parts.
   *
   * `directoryName` is the picked directory's own name, which is the first segment
   * of each file's webkitRelativePath. The server requires every part to sit under
   * one shared first segment and takes that segment as the document's title, so a
   * relative path that already carries the name is sent unchanged and a bare one
   * has the name prepended.
   */
  async importDocument(
    directoryName: string,
    files: File[],
    options: { singleNewlineParagraphs?: boolean } = {},
  ): Promise<ImportResponse> {
    if (files.length === 0) {
      throw new Error("Import needs at least one file");
    }
    const form = new FormData();
    for (const file of files) {
      form.append("files", file, partName(directoryName, file.webkitRelativePath));
    }
    if (options.singleNewlineParagraphs === true) {
      form.append("single_newline_paragraphs", "true");
    }
    return request<ImportResponse>(this.url("/import"), { method: "POST", body: form });
  }
}