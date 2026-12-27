import type { ApiClient } from "../api/client";
import type { ExportTemplate } from "../api/exportTypes";
import { BUILDING, WordPages, type BuiltWordFile } from "./wordPreview";

export interface ChapterPreviewOptions {
  api: Pick<ApiClient, "listExportTemplates" | "previewExportTemplate">;
  documentId: () => string | null;
  /** Save the open chapter's edits; answers why they could not be saved, or null when nothing is left unsaved. */
  saveEdits: () => Promise<string | null>;
  /** Hears why there is no preview, and null when that no longer holds. */
  onFailure: (reason: string | null) => void;
  /** Hears of a failed save after the writer has left the preview. */
  onMessage: (text: string) => void;
}

/** The open chapter as an export would show it, in the template picked from `templateSelect`. */
export class ChapterPreview {
  readonly element: HTMLElement;
  readonly templateSelect: HTMLSelectElement;

  private readonly status: HTMLElement;
  private readonly pages = new WordPages();
  private templates: ExportTemplate[] = [];
  private documentId: string | null = null;
  private chapterId: string | null = null;
  private openings = 0;

  constructor(private readonly options: ChapterPreviewOptions) {
    this.templateSelect = document.createElement("select");
    this.templateSelect.className = "chapter-preview-template";
    this.templateSelect.dataset.testid = "chapter-preview-template";
    this.templateSelect.setAttribute("aria-label", "Template");
    this.templateSelect.addEventListener("change", () => void this.showPages(() => this.build()));

    this.status = document.createElement("div");
    this.status.className = "chapter-preview-status";
    this.status.setAttribute("role", "status");
    this.status.hidden = true;
    this.element = document.createElement("div");
    this.element.className = "chapter-preview";
    this.element.dataset.testid = "chapter-preview";
    this.element.append(this.status, this.pages.element);
  }

  /** Save the edits, load the templates, which may have changed since the last time, and show the chapter. */
  async open(chapterId: string): Promise<void> {
    this.openings += 1;
    const mine = this.openings;
    this.chapterId = chapterId;
    await this.showPages(async () => {
      const unsaved = await this.options.saveEdits();
      const isLeft = mine !== this.openings;
      if (unsaved !== null) {
        if (isLeft) {
          this.options.onMessage(unsaved);
        }
        throw new Error(`Your unsaved edits could not be saved. ${unsaved}`);
      }
      if (!isLeft) {
        await this.loadTemplates(mine);
      }
      return this.build();
    });
  }

  close(): void {
    this.openings += 1;
    this.chapterId = null;
    this.pages.clear();
    this.status.hidden = true;
    this.options.onFailure(null);
  }

  /** Keep the template picked earlier for the same document, and otherwise start with the one it was last exported in. */
  private async loadTemplates(opening: number): Promise<void> {
    const documentId = this.options.documentId();
    const answer = await this.options.api.listExportTemplates(documentId ?? undefined);
    if (opening !== this.openings) {
      return;
    }
    const picked = documentId === this.documentId ? this.templateSelect.value : null;
    this.documentId = documentId;
    this.templates = answer.templates;
    this.templateSelect.replaceChildren(...this.templates.map(({ id, name }) => new Option(name, id)));
    const wanted = [picked, answer.last_used_id, this.templates[0]?.id];
    this.templateSelect.value = wanted.find((id) => this.templates.some((template) => template.id === id)) ?? "";
  }

  private async build(): Promise<BuiltWordFile> {
    const template = this.templates.find(({ id }) => id === this.templateSelect.value);
    if (template === undefined || this.documentId === null || this.chapterId === null) {
      throw new Error("There is nothing to preview.");
    }
    const file = await this.options.api.previewExportTemplate(this.documentId, template.settings, this.chapterId);
    return { file, dropCap: template.settings.drop_cap };
  }

  private async showPages(build: () => Promise<BuiltWordFile>): Promise<void> {
    this.options.onFailure(null);
    this.status.textContent = BUILDING;
    this.status.hidden = false;
    const failure = await this.pages.show(build);
    if (failure === null) {
      return;
    }
    this.status.hidden = true;
    if (failure !== "") {
      this.options.onFailure(`There is no preview. ${failure}`);
    }
  }
}
