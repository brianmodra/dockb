const PLAIN_NUMBER = /^\d+(\.\d+)?$/;
const PROBE_SIZE_PX = 100;

/**
 * Space the lines as Word does, which `docx-preview` gets wrong in two ways. It
 * counts a multiple from the type size, and Word from the font's own line
 * height. It also gives a paragraph's font to its text only, so the browser makes
 * room on each line for the default font as well. *root* must be on screen, so
 * that its fonts can be measured.
 */
export function spaceLinesAsWordDoes(root: ShadowRoot): void {
  for (const style of root.querySelectorAll("style")) {
    for (const rule of style.sheet?.cssRules ?? []) {
      if (rule instanceof CSSStyleRule && PLAIN_NUMBER.test(rule.style.lineHeight)) {
        rule.style.lineHeight = `calc(${rule.style.lineHeight} * var(--font-line-height, 1))`;
      }
    }
  }
  const paragraphs = Array.from(root.querySelectorAll<HTMLElement>("p"), (element) => {
    const { fontFamily, fontSize } = getComputedStyle(element.querySelector("span") ?? element);
    return { element, fontFamily, fontSize };
  });
  const heights = new Map<string, number>();
  for (const { fontFamily } of paragraphs) {
    if (!heights.has(fontFamily)) {
      heights.set(fontFamily, fontLineHeight(root, fontFamily));
    }
  }
  for (const { element, fontFamily, fontSize } of paragraphs) {
    element.style.fontFamily = fontFamily;
    element.style.fontSize = fontSize;
    element.style.setProperty("--font-line-height", String(heights.get(fontFamily)));
  }
}

/** The height of a line of *font* as a multiple of its size. */
function fontLineHeight(root: ShadowRoot, font: string): number {
  const probe = document.createElement("div");
  probe.style.cssText = `position: absolute; visibility: hidden; line-height: normal; font-size: ${PROBE_SIZE_PX}px;`;
  probe.style.fontFamily = font;
  probe.textContent = "x";
  root.append(probe);
  const height = probe.getBoundingClientRect().height / PROBE_SIZE_PX;
  probe.remove();
  return height || 1;
}
