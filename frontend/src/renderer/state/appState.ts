import type { ApiClient } from "../api/client";
import type { AppState, AppStatePatch, ChapterListField, DialogueQuotes, EditorFont } from "../api/types";
import { reportError } from "../log";

/** The time the server starts waiting AI work when the writer has chosen none. */
export const DEFAULT_AFTER_HOURS_START = "22:00";

/** The font WYSIWYG text is shown in when the writer has chosen none. */
export const DEFAULT_EDITOR_FONT: EditorFont = "andrea-typed";

/** The size of the editor's text, in pixels, when the writer has chosen none. */
export const DEFAULT_EDITOR_FONT_SIZE = 18;

/** The kind of quote new documents put their dialogue in when the writer has chosen none. */
export const DEFAULT_DIALOGUE_QUOTES: DialogueQuotes = "double";

function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

export interface AppStateControllerOptions {
  onMessage?: (text: string) => void;
}

export class AppStateController {
  constructor(
    private readonly api: Pick<ApiClient, "getAppState" | "putAppState">,
    private readonly options: AppStateControllerOptions = {},
  ) {}

  async load(): Promise<AppState> {
    try {
      return await this.api.getAppState();
    } catch (error) {
      reportError("Load app state", error, this.options.onMessage);
      return { last_document_id: null, panel_widths: null, edit_mode: null, chapter_list_fields: null, raw_markdown_enabled: null };
    }
  }

  async saveLastDocument(documentId: string | null): Promise<void> {
    await this.persist({ last_document_id: documentId });
  }

  async saveEditMode(editMode: string): Promise<void> {
    await this.persist({ edit_mode: editMode });
  }

  async saveRawMarkdownEnabled(enabled: boolean): Promise<void> {
    await this.persist({ raw_markdown_enabled: enabled });
  }

  async saveEditorFont(font: EditorFont): Promise<void> {
    await this.persist({ editor_font: font });
  }

  async saveEditorFontSize(size: number): Promise<void> {
    await this.persist({ editor_font_size: size });
  }

  async saveNewDocumentQuotes(quotes: DialogueQuotes): Promise<void> {
    await this.persist({ dialogue_quotes: quotes });
  }

  async saveAfterHoursStart(start: string): Promise<void> {
    await this.persist({ after_hours_start: start, time_zone: browserTimeZone() });
  }

  /** Stores the writer's current time zone when it is not the one *saved* holds, so after hours follow the writer when they travel. */
  async syncTimeZone(saved: AppState): Promise<void> {
    const zone = browserTimeZone();
    if (saved.time_zone !== zone) {
      await this.persist({ time_zone: zone });
    }
  }

  async savePanelWidths(panelWidths: Record<string, number>): Promise<void> {
    await this.persist({ panel_widths: panelWidths });
  }

  async saveChapterListFields(fields: ChapterListField[]): Promise<void> {
    await this.persist({ chapter_list_fields: fields });
  }

  private async persist(patch: AppStatePatch): Promise<void> {
    try {
      await this.api.putAppState(patch);
    } catch (error) {
      reportError("Save app state", error, this.options.onMessage);
    }
  }
}