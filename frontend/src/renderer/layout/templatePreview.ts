import type { TemplateSettings } from "../api/exportTypes";
import { openWordPreview } from "./wordPreview";

export type TemplatePreviewTab = "title" | "chapter";

/** Build one tab of a template's preview with *settings*, which need not be saved. */
export type BuildTemplatePreview = (settings: TemplateSettings, tab: TemplatePreviewTab) => Promise<Blob>;

const TABS: Array<[TemplatePreviewTab, string]> = [
  ["title", "Title"],
  ["chapter", "Chapter"],
];

/** Sample pages in the look of *settings*. A tab is built when it is first opened. */
export function openTemplatePreview(settings: TemplateSettings, build: BuildTemplatePreview): void {
  const built = new Map<TemplatePreviewTab, Promise<Blob>>();
  const tabs = document.createElement("div");
  tabs.className = "word-preview-tabs";
  tabs.setAttribute("role", "tablist");
  const preview = openWordPreview({
    title: "Template preview",
    buttons: [{ label: "Close", testId: "template-preview-close" }],
    tabs,
  });
  preview.overlay.buttons["template-preview-close"].addEventListener("click", () => preview.overlay.close());

  const buttons = new Map<TemplatePreviewTab, HTMLButtonElement>();
  const open = (tab: TemplatePreviewTab): void => {
    buttons.forEach((button, key) => button.setAttribute("aria-selected", String(key === tab)));
    void preview.show(() => {
      const file = built.get(tab) ?? build(settings, tab);
      built.set(tab, file);
      file.catch(() => built.delete(tab));
      return file;
    }, settings.drop_cap.gap_mm);
  };
  for (const [tab, label] of TABS) {
    if (tab === "title" && !settings.title_page.enabled) {
      continue;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "word-preview-tab";
    button.dataset.testid = `template-preview-tab-${tab}`;
    button.setAttribute("role", "tab");
    button.textContent = label;
    button.addEventListener("click", () => open(tab));
    buttons.set(tab, button);
    tabs.append(button);
  }
  open(settings.title_page.enabled ? "title" : "chapter");
}
