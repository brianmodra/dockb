import type { ApiClient } from "../api/client";
import type { ExportTemplate } from "../api/exportTypes";
import { errorText } from "../api/errorText";
import { confirmModal } from "./modals";
import { openOverlay } from "./overlay";
import { openTemplateForm } from "./templateForm";
import type { BuildTemplatePreview } from "./templatePreview";

export interface TemplatesDialogOptions {
  api: Pick<ApiClient, "listExportTemplates" | "createExportTemplate" | "updateExportTemplate" | "deleteExportTemplate">;
  buildPreview: BuildTemplatePreview | null;
}

/** The writer's export templates, to make, change, copy and delete. Resolves once the dialog closes. */
export function openTemplatesDialog({ api, buildPreview }: TemplatesDialogOptions): Promise<void> {
  return new Promise((resolve) => {
    const overlay = openOverlay({
      title: "Export templates",
      buttons: [
        { label: "New…", testId: "templates-new", disabled: true },
        { label: "Close", testId: "templates-close" },
      ],
    });
    const list = document.createElement("div");
    list.className = "template-list";
    list.dataset.testid = "templates-list";
    const problem = document.createElement("div");
    problem.className = "modal-warning";
    problem.dataset.testid = "templates-problem";
    problem.hidden = true;
    overlay.body.append(list, problem);
    let builtIn: ExportTemplate | null = null;

    const showProblem = (what: string, error: unknown): void => {
      problem.textContent = `${what}: ${errorText(error)}`;
      problem.hidden = false;
    };

    const reload = async (): Promise<void> => {
      try {
        const { templates } = await api.listExportTemplates();
        builtIn = templates.find((template) => template.read_only) ?? null;
        overlay.buttons["templates-new"].disabled = builtIn === null;
        list.replaceChildren(...templates.map(row));
        problem.hidden = true;
      } catch (error) {
        showProblem("Could not load the templates", error);
      }
    };

    const createFrom = async (source: ExportTemplate, title: string, name: string): Promise<void> => {
      const saved = await openTemplateForm({
        title,
        name,
        settings: source.settings,
        buildPreview,
        save: async (chosenName, settings) => {
          await api.createExportTemplate(chosenName, settings);
        },
      });
      if (saved) {
        await reload();
      }
    };

    const edit = async (template: ExportTemplate): Promise<void> => {
      const saved = await openTemplateForm({
        title: "Edit template",
        name: template.name,
        settings: template.settings,
        buildPreview,
        save: async (name, settings) => {
          await api.updateExportTemplate(template.id, name, settings);
        },
      });
      if (saved) {
        await reload();
      }
    };

    const remove = async (template: ExportTemplate): Promise<void> => {
      const confirmed = await confirmModal({
        title: "Delete template",
        message: `Are you sure you want to delete "${template.name}"?`,
        confirmLabel: "Delete",
      });
      if (!confirmed) {
        return;
      }
      try {
        await api.deleteExportTemplate(template.id);
      } catch (error) {
        showProblem("Could not delete the template", error);
        return;
      }
      await reload();
    };

    function row(template: ExportTemplate): HTMLElement {
      const element = document.createElement("div");
      element.className = "template-row";
      element.dataset.testid = "template-row";
      const name = document.createElement("span");
      name.className = "template-row-name";
      name.textContent = template.name;
      element.append(name);
      const button = (label: string, testid: string, onClick: () => Promise<void>): void => {
        const control = document.createElement("button");
        control.type = "button";
        control.className = "modal-button";
        control.dataset.testid = testid;
        control.textContent = label;
        control.addEventListener("click", () => void onClick());
        element.append(control);
      };
      if (!template.read_only) {
        button("Edit…", "template-edit", () => edit(template));
      }
      button("Copy…", "template-copy", () => createFrom(template, "Copy template", `${template.name} copy`));
      if (!template.read_only) {
        button("Delete", "template-delete", () => remove(template));
      }
      return element;
    }

    overlay.buttons["templates-new"].addEventListener("click", () => {
      if (builtIn !== null) {
        void createFrom(builtIn, "New template", "");
      }
    });
    overlay.buttons["templates-close"].addEventListener("click", () => {
      overlay.close();
      resolve();
    });
    void reload();
  });
}
