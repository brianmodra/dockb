import type { TemplateSettings } from "../api/exportTypes";
import { errorText } from "../api/errorText";
import { labelled, textInput } from "./formFields";
import { openOverlay } from "./overlay";
import { openTemplatePreview, type BuildTemplatePreview } from "./templatePreview";
import { SUGGESTED_FONTS, TEMPLATE_FIELD_GROUPS, type TemplateField } from "./templateFields";

type LengthUnit = "mm" | "in";

const MM_PER_INCH = 25.4;
const LENGTH_UNIT_KEY = "dockb.export.lengthUnit";
const FONT_LIST_ID = "template-font-suggestions";
/** Single spacing of an ordinary font, as a multiple of its size. */
const SINGLE_SPACING = 1.15;

export interface TemplateFormOptions {
  title: string;
  name: string;
  settings: TemplateSettings;
  /** Keep the template; a rejection is shown in the form, which stays open. */
  save: (name: string, settings: TemplateSettings) => Promise<void>;
  /** Null when there is no chapter to show, which turns the Preview button off. */
  buildPreview: BuildTemplatePreview | null;
}

type Settings = Record<string, unknown>;

function valueAt(settings: TemplateSettings, path: readonly string[]): unknown {
  return path.reduce<unknown>((value, key) => (value as Settings)[key], settings);
}

function setValueAt(settings: TemplateSettings, path: readonly string[], value: unknown): void {
  const parent = valueAt(settings, path.slice(0, -1)) as Settings;
  parent[path[path.length - 1]] = value;
}

function shownLength(mm: number, unit: LengthUnit): string {
  return unit === "mm" ? String(Number(mm.toFixed(2))) : String(Number((mm / MM_PER_INCH).toFixed(3)));
}

/** Keep the spacing looking about the same when its kind changes, because "2" means 2 points as an exact spacing. */
function convertLineSpacing(settings: TemplateSettings, path: readonly string[]): void {
  const style = valueAt(settings, path.slice(0, -2)) as TemplateSettings["body"];
  const points = style.size_pt * SINGLE_SPACING;
  const { kind, value } = style.line_spacing;
  style.line_spacing.value = kind === "exact" ? Math.round(value * points) : Number((value / points).toFixed(2));
}

/** The form for one template. Resolves once the form closes, to whether the template was saved. */
export function openTemplateForm(options: TemplateFormOptions): Promise<boolean> {
  return new Promise((resolve) => {
    const settings = structuredClone(options.settings);
    let unit: LengthUnit = window.localStorage.getItem(LENGTH_UNIT_KEY) === "in" ? "in" : "mm";
    const unreadable = new Set<TemplateField>();
    const refreshers: Array<() => void> = [];

    const overlay = openOverlay({
      title: options.title,
      buttons: [
        { label: "Cancel", testId: "template-cancel" },
        { label: "Preview", testId: "template-preview" },
        { label: "Save", testId: "template-save", primary: true },
      ],
    });
    overlay.dialog.classList.add("template-dialog");
    const save = overlay.buttons["template-save"];
    const preview = overlay.buttons["template-preview"];
    const { buildPreview } = options;
    if (buildPreview === null) {
      preview.title = "Open a document with a chapter to see a preview.";
    }

    const name = textInput("template-name", options.name);
    const problem = document.createElement("div");
    problem.className = "modal-warning";
    problem.dataset.testid = "template-problem";
    problem.hidden = true;

    const refresh = (): void => {
      refreshers.forEach((refreshField) => refreshField());
      save.disabled = name.value.trim() === "" || unreadable.size > 0;
      preview.disabled = buildPreview === null || unreadable.size > 0;
    };

    const unitSelect = document.createElement("select");
    unitSelect.className = "modal-input";
    unitSelect.dataset.testid = "template-length-unit";
    unitSelect.append(new Option("Millimetres", "mm"), new Option("Inches", "in"));
    unitSelect.value = unit;
    unitSelect.addEventListener("change", () => {
      unit = unitSelect.value as LengthUnit;
      window.localStorage.setItem(LENGTH_UNIT_KEY, unit);
      refresh();
    });

    const groups = document.createElement("div");
    groups.className = "template-groups";
    for (const group of TEMPLATE_FIELD_GROUPS) {
      const details = document.createElement("details");
      details.className = "template-group";
      details.dataset.testid = `template-group-${group.key}`;
      const summary = document.createElement("summary");
      summary.textContent = group.title;
      details.append(summary);
      if (group.note !== undefined) {
        const note = document.createElement("p");
        note.className = "modal-note";
        note.textContent = group.note;
        details.append(note);
      }
      for (const field of group.fields) {
        details.append(fieldRow(field));
      }
      groups.append(details);
    }

    const fonts = document.createElement("datalist");
    fonts.id = FONT_LIST_ID;
    fonts.append(...SUGGESTED_FONTS.map((font) => new Option(font, font)));
    overlay.body.append(labelled("Name", name), labelled("Show lengths in", unitSelect), groups, fonts, problem);

    function fieldRow(field: TemplateField): HTMLElement {
      const testid = `template-${field.path.join("-")}`;
      const set = (value: unknown): void => {
        unreadable.delete(field);
        setValueAt(settings, field.path, value);
        refresh();
      };
      let control: HTMLInputElement | HTMLSelectElement;
      let show: () => void;
      if (field.kind === "checkbox") {
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.dataset.testid = testid;
        checkbox.addEventListener("change", () => set(checkbox.checked));
        show = () => {
          checkbox.checked = valueAt(settings, field.path) as boolean;
        };
        control = checkbox;
      } else if (field.kind === "select") {
        const select = document.createElement("select");
        select.className = "modal-input";
        select.dataset.testid = testid;
        select.append(...field.choices.map(([value, label]) => new Option(label, value)));
        select.addEventListener("change", () => {
          set(select.value);
          if (field.path.includes("line_spacing")) {
            convertLineSpacing(settings, field.path);
            refresh();
          }
        });
        show = () => {
          select.value = valueAt(settings, field.path) as string;
        };
        control = select;
      } else if (field.kind === "number" || field.kind === "length") {
        const input = textInput(testid, "");
        input.type = "number";
        input.step = field.kind === "number" && field.whole === true ? "1" : "any";
        input.addEventListener("input", () => {
          const typed = input.valueAsNumber;
          const isReadable = Number.isFinite(typed) && (input.step !== "1" || Number.isInteger(typed));
          if (isReadable) {
            set(field.kind === "length" && unit === "in" ? typed * MM_PER_INCH : typed);
          } else {
            unreadable.add(field);
            refresh();
          }
        });
        show = () => {
          // The box being typed in is left alone, or "1." would turn into "1" under the writer's hands.
          if (document.activeElement !== input && !unreadable.has(field)) {
            const value = valueAt(settings, field.path) as number;
            input.value = field.kind === "length" ? shownLength(value, unit) : String(value);
          }
        };
        control = input;
      } else {
        const input = textInput(testid, "");
        const emptyMeans = field.kind === "font" ? field.emptyMeans : undefined;
        if (field.kind === "font") {
          input.setAttribute("list", FONT_LIST_ID);
          input.placeholder = emptyMeans ?? "";
        }
        input.addEventListener("input", () => set(emptyMeans !== undefined && input.value.trim() === "" ? null : input.value));
        show = () => {
          if (document.activeElement !== input) {
            input.value = (valueAt(settings, field.path) as string | null) ?? "";
          }
        };
        control = input;
      }
      refreshers.push(() => {
        show();
        control.disabled = field.usedWhen?.(settings) === false;
        control.classList.toggle("is-unreadable", unreadable.has(field));
      });
      const row = labelled(field.label, control);
      if (field.kind === "checkbox") {
        row.replaceChildren(control, document.createTextNode(` ${field.label}`));
      }
      return row;
    }

    const close = (saved: boolean): void => {
      overlay.close();
      resolve(saved);
    };
    name.addEventListener("input", refresh);
    overlay.buttons["template-cancel"].addEventListener("click", () => close(false));
    preview.addEventListener("click", () => {
      if (buildPreview !== null) {
        openTemplatePreview(structuredClone(settings), buildPreview);
      }
    });
    save.addEventListener("click", () => {
      save.disabled = true;
      problem.hidden = true;
      options.save(name.value.trim(), settings).then(
        () => close(true),
        (error) => {
          problem.textContent = errorText(error);
          problem.hidden = false;
          refresh();
        },
      );
    });
    refresh();
    name.focus();
  });
}
