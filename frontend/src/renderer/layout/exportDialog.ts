import type { ApiClient } from "../api/client";
import type { ContactDetails, ExportRequest, ExportTemplate } from "../api/exportTypes";
import { errorText } from "../api/errorText";
import type { NamedFile } from "../api/http";
import { labelled } from "./formFields";
import { openOverlay } from "./overlay";
import { openWordPreview } from "./wordPreview";

export interface ExportDialogOptions {
  api: Pick<
    ApiClient,
    | "listExportTemplates"
    | "getContactDetails"
    | "getDocumentAttrs"
    | "getMe"
    | "listExportHeadings"
    | "exportDocument"
    | "rememberExportTemplate"
  >;
  documentId: string;
  documentTitle: string;
  /** The document's chapters in order, without its Character chapters. */
  chapters: Array<{ id: string; title: string }>;
  /** The one chapter to start with ticked, or null to start with the whole document. */
  chosenChapterId: string | null;
  /** Resolves when no change to the document's settings is still being saved. */
  settingsSaved: Promise<void>;
  /** Save the open chapter's edits; false when they could not be saved. */
  saveEdits: () => Promise<boolean>;
  saveFile: (file: NamedFile) => void;
  /** Let the writer change their templates; resolves when they are done. */
  editTemplates: () => Promise<void>;
  onMessage: (text: string) => void;
}

const UNSAVED_EDITS = "Your unsaved edits could not be saved, so nothing was exported.";

/** Choose what to export and how, look at it first if wanted, and save the file. */
export function openExportDialog(options: ExportDialogOptions): void {
  const { api, documentId, chapters } = options;
  const overlay = openOverlay({
    title: `Export "${options.documentTitle}"`,
    buttons: [
      { label: "Cancel", testId: "export-cancel" },
      { label: "Preview", testId: "export-preview", disabled: true },
      { label: "Export", testId: "export-confirm", primary: true, disabled: true },
    ],
  });
  overlay.dialog.classList.add("export-dialog");

  const whole = scopeChoice("export-whole", "Whole document", options.chosenChapterId === null);
  const chosen = scopeChoice("export-chosen", "Chosen chapters", options.chosenChapterId !== null);
  const list = document.createElement("div");
  list.className = "export-chapters";
  const rows = chapters.map((chapter) => {
    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.dataset.testid = "export-chapter";
    tick.checked = chapter.id === options.chosenChapterId;
    const title = document.createElement("span");
    title.textContent = chapter.title;
    const heading = document.createElement("span");
    heading.className = "export-heading";
    heading.dataset.testid = "export-heading";
    const row = document.createElement("label");
    row.className = "export-chapter";
    row.append(tick, title, heading);
    list.append(row);
    return { id: chapter.id, tick, heading };
  });

  const templateSelect = document.createElement("select");
  templateSelect.className = "modal-input";
  templateSelect.dataset.testid = "export-template";
  const editTemplates = document.createElement("button");
  editTemplates.type = "button";
  editTemplates.className = "modal-button";
  editTemplates.dataset.testid = "export-edit-templates";
  editTemplates.textContent = "Edit templates…";
  const format = document.createElement("select");
  format.className = "modal-input";
  format.dataset.testid = "export-format";
  format.append(new Option("Word (.docx)", "docx"));
  const warnings = document.createElement("div");
  warnings.dataset.testid = "export-warnings";
  const problem = document.createElement("div");
  problem.className = "modal-warning";
  problem.dataset.testid = "export-problem";
  problem.hidden = true;
  overlay.body.append(
    whole.label,
    chosen.label,
    list,
    labelled("Template", templateSelect),
    editTemplates,
    labelled("Format", format),
    warnings,
    problem,
  );

  let templates: ExportTemplate[] = [];
  let contact: ContactDetails | null = null;
  let byline: string | null = null;
  let username = "";
  let busy = false;
  let headingsRequest = 0;

  const template = (): ExportTemplate | undefined => templates.find(({ id }) => id === templateSelect.value);
  const tickedIds = (): string[] => rows.filter(({ tick }) => tick.checked).map(({ id }) => id);

  const showProblem = (text: string): void => {
    problem.textContent = text;
    problem.hidden = text === "";
  };

  const warningTexts = (): string[] => {
    const texts: string[] = [];
    const legalName = contact?.legal_name.trim() ?? "";
    if (byline !== null && legalName === "" && byline.trim() === "") {
      texts.push("The document has no author, so the byline is empty. Set it in Settings → Document…");
    } else if (byline !== null && legalName === "" && byline.trim() === username) {
      texts.push(`The byline is your username, "${username}". Change the author in Settings → Document…`);
    }
    const titlePage = template()?.settings.title_page;
    const isContactShown = whole.radio.checked && titlePage?.enabled === true && titlePage.contact_details;
    if (isContactShown && contact !== null && Object.values(contact).every((detail) => detail.trim() === "")) {
      texts.push("The title page has no contact details to show. Add them in your user settings.");
    }
    return texts;
  };

  /** Says when the server puts the legal name in place of an author that is empty or an account name. */
  const bylineNote = (): string | null => {
    const legalName = contact?.legal_name.trim() ?? "";
    const isReplaced = byline !== null && legalName !== "" && ["", username].includes(byline.trim()) && byline.trim() !== legalName;
    return isReplaced
      ? `The byline will be your legal name, "${legalName}". To use another name, set the author in Settings → Document…`
      : null;
  };

  const refresh = (): void => {
    rows.forEach(({ tick }) => {
      tick.disabled = busy || whole.radio.checked;
    });
    for (const control of [whole.radio, chosen.radio, templateSelect, editTemplates, format]) {
      control.disabled = busy;
    }
    const canExport = !busy && template() !== undefined && (whole.radio.checked || tickedIds().length > 0);
    overlay.buttons["export-preview"].disabled = !canExport;
    overlay.buttons["export-confirm"].disabled = !canExport;
    const note = bylineNote();
    warnings.replaceChildren(
      ...(note === null ? [] : [messageLine("modal-note", note)]),
      ...warningTexts().map((text) => messageLine("modal-warning", text)),
    );
  };

  const loadHeadings = async (): Promise<void> => {
    headingsRequest += 1;
    const mine = headingsRequest;
    const chosenTemplate = template();
    if (chosenTemplate === undefined) {
      return;
    }
    try {
      const headings = await api.listExportHeadings(documentId, chosenTemplate.id);
      if (mine === headingsRequest) {
        const lines = new Map(headings.map((heading) => [heading.chapter_id, heading.lines.join(" / ")]));
        rows.forEach(({ id, heading }) => {
          heading.textContent = lines.get(id) ?? "";
        });
      }
    } catch (error) {
      if (mine === headingsRequest) {
        showProblem(`Could not load the headings: ${errorText(error)}`);
      }
    }
  };

  /** Load the templates and select *preferredId*, or the one the document last used. */
  const loadTemplates = async (preferredId?: string): Promise<void> => {
    try {
      const answer = await api.listExportTemplates(documentId);
      templates = answer.templates;
      templateSelect.replaceChildren(...templates.map(({ id, name }) => new Option(name, id)));
      const wanted = [preferredId, answer.last_used_id, templates[0]?.id];
      templateSelect.value = wanted.find((id) => templates.some((candidate) => candidate.id === id)) ?? "";
    } catch (error) {
      showProblem(`Could not load the templates: ${errorText(error)}`);
    }
    refresh();
    await loadHeadings();
  };

  /** Save the writer's edits, then build the file with the dialog's choices. */
  const build = async (request: ExportRequest): Promise<NamedFile> => {
    await options.settingsSaved;
    if (!(await options.saveEdits())) {
      throw new Error(UNSAVED_EDITS);
    }
    return api.exportDocument(documentId, request);
  };

  const request = (): ExportRequest => ({
    template_id: templateSelect.value,
    format: "docx",
    chapter_ids: whole.radio.checked ? null : tickedIds(),
  });

  const deliver = (file: NamedFile, templateId: string): void => {
    options.saveFile(file);
    options.onMessage(`Exported "${file.name}".`);
    void api
      .rememberExportTemplate(documentId, templateId)
      .catch((error) => options.onMessage(`Could not remember the template: ${errorText(error)}`));
    overlay.close();
  };

  const exportNow = async (): Promise<void> => {
    const chosenRequest = request();
    busy = true;
    showProblem("");
    refresh();
    try {
      const file = await build(chosenRequest);
      const isCancelled = !overlay.element.isConnected;
      if (!isCancelled) {
        deliver(file, chosenRequest.template_id);
      }
    } catch (error) {
      busy = false;
      showProblem(errorText(error));
      refresh();
    }
  };

  const openPreview = (): void => {
    const chosenRequest = request();
    const gap = template()?.settings.drop_cap.gap_mm ?? 0;
    const preview = openWordPreview({
      title: "Export preview",
      buttons: [
        { label: "Back", testId: "export-preview-back" },
        { label: "Export", testId: "export-preview-confirm", primary: true, disabled: true },
      ],
    });
    preview.overlay.buttons["export-preview-back"].addEventListener("click", () => preview.overlay.close());
    const confirm = preview.overlay.buttons["export-preview-confirm"];
    void preview.show(async () => {
      const file = await build(chosenRequest);
      confirm.disabled = false;
      confirm.addEventListener("click", () => {
        preview.overlay.close();
        deliver(file, chosenRequest.template_id);
      });
      return file.content;
    }, gap);
  };

  for (const radio of [whole.radio, chosen.radio]) {
    radio.addEventListener("change", refresh);
  }
  rows.forEach(({ tick }) => tick.addEventListener("change", refresh));
  templateSelect.addEventListener("change", () => {
    refresh();
    void loadHeadings();
  });
  editTemplates.addEventListener("click", () => {
    void options.editTemplates().then(() => loadTemplates(templateSelect.value));
  });
  overlay.buttons["export-cancel"].addEventListener("click", () => overlay.close());
  overlay.buttons["export-preview"].addEventListener("click", openPreview);
  overlay.buttons["export-confirm"].addEventListener("click", () => void exportNow());

  refresh();
  void loadTemplates();
  // The warnings are only advice, so details that cannot be loaded leave their warning out.
  void Promise.allSettled([api.getContactDetails(), options.settingsSaved.then(() => api.getDocumentAttrs(documentId)), api.getMe()]).then(
    ([details, attrs, session]) => {
      contact = details.status === "fulfilled" ? details.value : null;
      byline = attrs.status === "fulfilled" ? attrs.value.author : null;
      username = session.status === "fulfilled" ? session.value.user.username : "";
      refresh();
    },
  );
}

function messageLine(className: string, text: string): HTMLElement {
  const line = document.createElement("div");
  line.className = className;
  line.textContent = text;
  return line;
}

function scopeChoice(testid: string, text: string, checked: boolean): { label: HTMLElement; radio: HTMLInputElement } {
  const radio = document.createElement("input");
  radio.type = "radio";
  radio.name = "export-scope";
  radio.dataset.testid = testid;
  radio.checked = checked;
  const label = document.createElement("label");
  label.className = "modal-field-label";
  label.append(radio, document.createTextNode(` ${text}`));
  return { label, radio };
}
