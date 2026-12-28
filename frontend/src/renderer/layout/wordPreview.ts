import { errorText } from "../api/errorText";
import type { TemplateSettings } from "../api/exportTypes";
import { placeDropCaps } from "./dropCaps";
import { spaceLinesAsWordDoes } from "./lineSpacing";
import { splitPages } from "./splitPages";
import { openOverlay, type Overlay, type OverlayButtonSpec } from "./overlay";

/** What a preview says until its pages are ready. */
export const BUILDING = "Building the preview…";

const POINTS_PER_MM = 72 / 25.4;

/** What the file does not say in a way the preview can read. */
export type DropCapSize = Pick<TemplateSettings["drop_cap"], "height_lines" | "gap_mm">;

/**
 * `docx-preview` names its classes after the file's style ids. It floats a drop
 * cap in the paragraph but ignores one in the margin, which therefore has no
 * `float` of its own and is moved out of the text here.
 */
const PREVIEW_CSS = `
:host { all: initial; display: block; }
.docx-wrapper { padding: 16px !important; background: var(--accent-stone) !important; }
p.docx_dropcap { margin-right: var(--drop-cap-gap) !important; }
p.docx_dropcap span { position: relative; top: var(--letter-shift, 0); }
p.docx_dropcap:not([style*="float"]) { position: absolute; transform: translateX(-100%); margin-right: 0 !important; padding-right: var(--drop-cap-gap); }
`;

/** Show a `.docx` file in *container*, which must be on screen, in a shadow root so that its styles and the editor's do not affect each other. */
export async function renderWordFile(container: HTMLElement, file: Blob, dropCap: DropCapSize): Promise<void> {
  const { renderAsync } = await import("docx-preview");
  const root = container.shadowRoot ?? container.attachShadow({ mode: "open" });
  const pages = document.createElement("div");
  const fileStyles = document.createElement("div");
  // `experimental` turns on tab stops, which put the title page's word count at the right margin.
  await renderAsync(file, pages, fileStyles, { renderAltChunks: false, experimental: true });
  removeEmptyPages(pages);
  const ownStyles = document.createElement("style");
  ownStyles.textContent = PREVIEW_CSS;
  container.style.setProperty("--drop-cap-gap", `${dropCap.gap_mm * POINTS_PER_MM}pt`);
  root.replaceChildren(fileStyles, ownStyles, pages);
  spaceLinesAsWordDoes(root);
  placeDropCaps(pages, dropCap.height_lines);
  splitPages(pages);
  numberPages(pages);
}

/** `docx-preview` ends a page before every chapter heading, even when nothing comes before the heading. */
function removeEmptyPages(pages: HTMLElement): void {
  for (const page of pages.querySelectorAll("section.docx")) {
    if (page.querySelector("article > *") === null) {
      page.remove();
    }
  }
}

/** `docx-preview` shows the number stored in the page field, which is the same on every page. */
function numberPages(pages: HTMLElement): void {
  let number = 0;
  for (const page of pages.querySelectorAll("section.docx")) {
    const fields = Array.from(page.querySelectorAll("header .docx_pagenumber, footer .docx_pagenumber")).filter(
      (field) => field.textContent !== "",
    );
    // The title page has no running header and is not counted.
    if (fields.length > 0) {
      number += 1;
    }
    for (const field of fields) {
      field.textContent = String(number);
    }
  }
}

export interface BuiltWordFile {
  file: Blob;
  dropCap: DropCapSize;
}

/** The scrolled pages of one Word file at a time. */
export class WordPages {
  readonly element: HTMLElement;
  private latest = 0;

  constructor() {
    this.element = document.createElement("div");
    this.element.className = "word-preview-pages";
    this.element.dataset.testid = "word-preview-pages";
  }

  /**
   * Show what *build* answers. Resolves with why that failed, "" when it did not, or null when
   * a newer call, or `clear`, came first.
   */
  async show(build: () => Promise<BuiltWordFile>): Promise<string | null> {
    this.clear();
    const mine = this.latest;
    const pages = document.createElement("div");
    this.element.append(pages);
    let failure = "";
    try {
      const { file, dropCap } = await build();
      if (mine !== this.latest) {
        return null;
      }
      try {
        await renderWordFile(pages, file, dropCap);
      } catch {
        failure = "The file was built, but it cannot be displayed here.";
      }
    } catch (error) {
      failure = errorText(error);
    }
    if (mine !== this.latest) {
      return null;
    }
    if (failure !== "") {
      pages.remove();
    }
    this.element.scrollTop = 0;
    return failure;
  }

  clear(): void {
    this.latest += 1;
    this.element.replaceChildren();
  }
}

export interface WordPreview {
  overlay: Overlay;
  /** Show what *build* answers, or why it failed. A newer call replaces an older one that is still waiting. */
  show: (build: () => Promise<Blob>, dropCap: DropCapSize) => Promise<void>;
}

/** A large read-only dialog for looking at a Word file. The caller decides what its buttons do. */
export function openWordPreview(options: { title: string; buttons: OverlayButtonSpec[]; tabs?: HTMLElement }): WordPreview {
  const overlay = openOverlay(options);
  overlay.dialog.classList.add("word-preview-dialog");
  const note = document.createElement("p");
  note.className = "modal-note";
  note.textContent = "Page breaks and page numbers may differ in Word.";
  const status = document.createElement("div");
  status.dataset.testid = "word-preview-status";
  const pages = new WordPages();
  if (options.tabs !== undefined) {
    overlay.body.append(options.tabs);
  }
  overlay.body.append(note, status, pages.element);

  const show = async (build: () => Promise<Blob>, dropCap: DropCapSize): Promise<void> => {
    status.className = "modal-note";
    status.textContent = BUILDING;
    status.hidden = false;
    const failure = await pages.show(async () => ({ file: await build(), dropCap }));
    if (failure !== null) {
      status.className = "modal-warning";
      status.textContent = failure;
      status.hidden = failure === "";
    }
  };
  return { overlay, show };
}
