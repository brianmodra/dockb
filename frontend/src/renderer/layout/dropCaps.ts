/** Leaves the line below a drop cap free when lengths are rounded. */
const ROUNDING_PX = 1;

/**
 * Make each drop cap as high as *heightLines* lines of the paragraph beside it,
 * and stand its letter on the last of those lines. `docx-preview` adds the
 * file's lowering of the letter to the height of the drop cap, which would push
 * another line aside. The line spacing must already be right.
 */
export function placeDropCaps(pages: HTMLElement, heightLines: number): void {
  for (const dropCap of pages.querySelectorAll<HTMLElement>("p.docx_dropcap")) {
    const beside = dropCap.nextElementSibling;
    const lineHeight = beside === null ? NaN : parseFloat(getComputedStyle(beside).lineHeight);
    if (beside === null || Number.isNaN(lineHeight)) {
      continue;
    }
    const height = `${heightLines * lineHeight - ROUNDING_PX}px`;
    dropCap.style.height = height;
    dropCap.style.minHeight = "0";
    dropCap.style.lineHeight = height;
    const letters = Array.from(dropCap.querySelectorAll<HTMLElement>("span"));
    for (const letter of letters) {
      letter.style.verticalAlign = "baseline";
    }
    const lastBaseline = firstBaseline(beside) + (heightLines - 1) * lineHeight;
    dropCap.style.setProperty("--letter-shift", `${lastBaseline - firstBaseline(dropCap)}px`);
  }
}

function firstBaseline(paragraph: Element): number {
  const mark = document.createElement("span");
  mark.style.cssText = "display: inline-block; width: 0; height: 0; min-height: 0;";
  paragraph.prepend(mark);
  const baseline = mark.getBoundingClientRect().bottom;
  mark.remove();
  return baseline;
}
