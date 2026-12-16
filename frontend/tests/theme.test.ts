// @vitest-environment node
import { describe, expect, it } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const css = readFileSync(
  fileURLToPath(new URL("../src/renderer/styles.css", import.meta.url)),
  "utf8",
);

const palette = readFileSync(
  fileURLToPath(new URL("../src/renderer/palette.css", import.meta.url)),
  "utf8",
);

function ruleBody(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`${escaped}\\s*\\{([\\s\\S]*?)\\}`));
  if (!match) {
    throw new Error(`no rule for ${selector}`);
  }
  return match[1];
}

/** The rule body with each palette variable replaced by its declared value, lower-cased. */
function resolvedRuleBody(selector: string): string {
  return ruleBody(selector)
    .replace(/var\((--[\w-]+)\)/g, (reference, name: string) => {
      const declared = palette.match(new RegExp(`${name}:\\s*([^;]+);`));
      return declared ? declared[1].trim() : reference;
    })
    .toLowerCase();
}

/** The `unicode-range` of each `@font-face` rule for *family*. */
function unicodeRanges(family: string): string[] {
  return Array.from(css.matchAll(/@font-face\s*\{([\s\S]*?)\}/g), (match) => match[1])
    .filter((face) => face.includes(`font-family: "${family}"`))
    .flatMap((face) => face.match(/unicode-range: ([^;]+);/)?.[1] ?? []);
}

function rangeCovers(range: string, character: string): boolean {
  const code = character.codePointAt(0)!;
  return range.split(",").some((part) => {
    const [first, last = first] = part.trim().replace("U+", "").split("-");
    return code >= parseInt(first, 16) && code <= parseInt(last, 16);
  });
}

describe("theme colours", () => {
  it("colours the scrollbar thumb #c7d3c0", () => {
    expect(resolvedRuleBody("::-webkit-scrollbar-thumb")).toContain("#c7d3c0");
  });

  it("colours the menubar background #e0e7ff", () => {
    expect(resolvedRuleBody('[data-testid="menubar"]')).toContain("#e0e7ff");
  });

  it("highlights a dragged resize handle #a5d4bc", () => {
    expect(resolvedRuleBody(".resize-handle.is-dragging")).toContain("#a5d4bc");
  });

  it("rests a resize handle slightly whiter than the panels it divides", () => {
    expect(resolvedRuleBody(".resize-handle")).toContain("background-color: #fcfbf9");
    expect(css).not.toContain(".resize-handle:hover");
  });

  it("paints only the middle third of a 12px resize handle, at rest and while dragged", () => {
    expect(ruleBody(".resize-handle")).toContain("box-sizing: border-box");
    expect(ruleBody(".resize-handle")).toContain("background-clip: padding-box");
    expect(ruleBody(".resize-handle.is-dragging")).toContain("background-color:");

    const vertical = ruleBody(".resize-handle--vertical");
    expect(vertical).toContain("width: 12px");
    expect(vertical).toContain("border-width: 0 4px");

    const horizontal = ruleBody(".resize-handle--horizontal");
    expect(horizontal).toContain("height: 12px");
    expect(horizontal).toContain("border-width: 4px 0");
  });

  it("blends each side of a vertical resize handle into the panel beside it", () => {
    const panelSide = resolvedRuleBody('[data-testid="panel-left"]').match(/background: ([^;]+);/)![1];
    const left = resolvedRuleBody('[data-testid="resize-handle-v-left"]');
    expect(left).toContain(`border-left-color: ${panelSide}`);
    expect(left).not.toContain("border-right-color");
    const right = resolvedRuleBody('[data-testid="resize-handle-v-right"]');
    expect(right).not.toContain("border-left-color");
    expect(right).toContain(`border-right-color: ${panelSide}`);
  });

  it("loads the fonts the writer can choose", () => {
    const faces = Array.from(css.matchAll(/@font-face\s*\{([\s\S]*?)\}/g), (match) => match[1]);
    const fonts = faces.map((face) => [
      face.match(/font-family: "([^"]+)"/)![1],
      face.match(/font-weight: (\w+)/)![1],
      face.match(/font-style: (\w+)/)?.[1] ?? "normal",
      face.match(/url\("([^"]+)"\)/)![1],
    ]);
    expect(fonts).toEqual([
      ["Andrea Typed", "normal", "normal", "./assets/andrea-typed-demo.otf"],
      ["Andrea Typed", "bold", "normal", "./assets/andrea-typed-bold-demo.otf"],
      ["Victoria Typewriter", "normal", "normal", "./assets/victoria-typewriter-regular.ttf"],
      ["Victoria Typewriter", "bold", "normal", "./assets/victoria-typewriter-bold.ttf"],
      ["Victoria Typewriter", "normal", "italic", "./assets/victoria-typewriter-italic.ttf"],
      ["Splendid 66", "normal", "normal", "./assets/splendid-66-regular.ttf"],
      ["Splendid 66", "bold", "normal", "./assets/splendid-66-bold.ttf"],
      ["Monospace", "normal", "normal", "./assets/monospace-regular.ttf"],
      ["Monospace", "bold", "normal", "./assets/monospace-bold.ttf"],
      ["Monospace", "normal", "italic", "./assets/monospace-oblique.ttf"],
      ["JMH Typewriter", "normal", "normal", "./assets/jmh-typewriter-regular.ttf"],
      ["JMH Typewriter", "bold", "normal", "./assets/jmh-typewriter-bold.ttf"],
    ]);
    for (const [, , , file] of fonts) {
      expect(existsSync(fileURLToPath(new URL(`../src/renderer/${file}`, import.meta.url)))).toBe(true);
    }
  });

  it("leaves accented letters to the fallback font, because Andrea Typed draws them without accents", () => {
    const ranges = unicodeRanges("Andrea Typed");
    expect(ranges).toHaveLength(2);
    for (const range of ranges) {
      expect(Array.from("aZ9.“”‘’").every((character) => rangeCovers(range, character))).toBe(true);
      expect(Array.from("éÉñüçøÿ").some((character) => rangeCovers(range, character))).toBe(false);
    }
  });

  it("leaves both curly double quotes to the fallback font, because Splendid 66 has only the closing one", () => {
    const ranges = unicodeRanges("Splendid 66");
    expect(ranges).toHaveLength(2);
    for (const range of ranges) {
      expect(Array.from("aZ9.’öå").every((character) => rangeCovers(range, character))).toBe(true);
      expect(Array.from("“”").some((character) => rangeCovers(range, character))).toBe(false);
    }
  });

  it("sets WYSIWYG text in the font the writer chose", () => {
    expect(ruleBody('[data-editor-font="courier"]')).toContain("--font-wysiwyg: var(--font-prose);");
    expect(ruleBody('[data-editor-font="victoria"]')).toContain(
      '--font-wysiwyg: "Victoria Typewriter", var(--font-prose);',
    );
    expect(ruleBody('[data-editor-font="splendid"]')).toContain('--font-wysiwyg: "Splendid 66", var(--font-prose);');
    expect(ruleBody('[data-editor-font="monospace"]')).toContain('--font-wysiwyg: "Monospace", var(--font-prose);');
    expect(ruleBody('[data-editor-font="jmh-typewriter"]')).toContain(
      '--font-wysiwyg: "JMH Typewriter", var(--font-prose);',
    );
  });

  it("sets WYSIWYG text in Andrea Typed by default and raw text in the prose font", () => {
    expect(css).toContain('--font-wysiwyg: "Andrea Typed", var(--font-prose);');
    expect(ruleBody(".edit-panel .ProseMirror")).toContain("font-family: var(--font-wysiwyg)");
    expect(ruleBody(".edit-panel .cm-scroller")).toContain("font-family: var(--font-prose)");
  });

  it("sizes the text of both editor modes by the writer's font size", () => {
    expect(ruleBody(".edit-panel .ProseMirror")).toContain("font-size: var(--editor-font-size)");
    expect(ruleBody(".edit-panel .cm-scroller")).toContain("font-size: var(--editor-font-size)");
  });

  it("tiles the halftone picture behind the edit area, 50% opaque over the edit colour", () => {
    const row = ruleBody(".main-row");
    expect(row).toContain("background-color: var(--color-edit-bg)");
    expect(row).toContain("color-mix(in srgb, var(--color-edit-bg) 50%, transparent)");
    expect(row).toContain('url("./assets/stain_halftone_tile_25.jpg")');
    expect(row).toContain("background-repeat: repeat");
    expect(ruleBody('[data-testid="panel-edit"]')).not.toContain("background");
    expect(ruleBody(".edit-panel")).not.toContain("background");
  });

  it("lets the panels above and below show through the sides of the horizontal resize handle", () => {
    const horizontal = ruleBody(".resize-handle--horizontal");
    expect(horizontal).toContain("margin: -4px 0");
    expect(horizontal).toContain("z-index: 1");
    expect(ruleBody(".resize-handle")).toContain("border: 0 solid transparent");
  });

  it("outlines and fills the resize grip only when hovered or focused from the keyboard", () => {
    const resting = ruleBody(".resize-grip");
    expect(resting).toContain("border: 1px solid transparent");
    expect(resting).toContain("border-radius: 4px");
    expect(resting).toContain("background: transparent");

    const revealed = ruleBody(".resize-grip:hover,\n.resize-grip:focus-visible");
    expect(revealed).toContain("border-color: var(--accent-dark-stone)");
    expect(revealed).toContain("background: var(--handle-hover-tint)");
  });

  it("colours the chat box background #d0e0dd", () => {
    expect(resolvedRuleBody(".chat-line")).toContain("#d0e0dd");
  });

  it("colours the message log and response area #eff3f2", () => {
    expect(resolvedRuleBody(".message-log")).toContain("#eff3f2");
    expect(resolvedRuleBody(".response-area")).toContain("#eff3f2");
  });

  it("colours the sparkles icon #c09000", () => {
    expect(resolvedRuleBody(".chat-sparkle")).toContain("#c09000");
  });

  it("styles the chapter header like the chapter list", () => {
    const header = ruleBody(".edit-panel .chapter-header");
    expect(header).toContain("font-family: var(--font-ui)");
    expect(header).toContain("font-size: 12px");
  });

  it("keeps a gap between a button row and whatever sits above it", () => {
    expect(ruleBody("* + .modal-buttons")).toContain("margin-top: 12px");
  });

  it("wraps a crowded button row with a gap between its rows", () => {
    const row = ruleBody(".modal-buttons");
    expect(row).toContain("flex-wrap: wrap");
    expect(row).toContain("gap: 8px");
  });

  it("keeps a gap above a modal button that is not in a button row", () => {
    expect(ruleBody(".modal-dialog :not(.modal-buttons) > .modal-button")).toContain("margin-top: 8px");
  });

  it("enlarges the settings cog to 18px", () => {
    expect(ruleBody('[data-testid="menu-Settings"]')).toContain("font-size: 18px");
  });
});
