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
  it("colours the scrollbar thumb with the scrollbar colour", () => {
    expect(ruleBody("::-webkit-scrollbar-thumb")).toContain("background: var(--scrollbar)");
    expect(css).toContain("scrollbar-color: var(--scrollbar) transparent");
    expect(palette).toMatch(/--scrollbar: #/);
  });

  it("draws 17px scrollbars, vertical and horizontal, with an 11px thumb", () => {
    expect(ruleBody("::-webkit-scrollbar")).toContain("width: 17px");
    expect(ruleBody("::-webkit-scrollbar")).toContain("height: 17px");
    expect(ruleBody("::-webkit-scrollbar-thumb")).toContain("border: 3px solid transparent");
    expect(ruleBody("::-webkit-scrollbar-thumb")).toContain("background-clip: padding-box");
  });

  it("sets scrollbar-color only where ::-webkit-scrollbar is unsupported, because it overrides the size", () => {
    expect(css.match(/scrollbar-color:/g)).toHaveLength(1);
    expect(css).toMatch(/@supports not selector\(::-webkit-scrollbar\) \{\s*\* \{\s*scrollbar-color:/);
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
      ["Alte Haas Grotesk", "normal", "normal", "./assets/alte-haas-grotesk-regular.ttf"],
      ["Alte Haas Grotesk", "bold", "normal", "./assets/alte-haas-grotesk-bold.ttf"],
      ["Liberation Sans", "normal", "normal", "./assets/liberation-sans-regular.ttf"],
      ["Liberation Sans", "bold", "normal", "./assets/liberation-sans-bold.ttf"],
      ["Liberation Sans", "normal", "italic", "./assets/liberation-sans-italic.ttf"],
      ["Liberation Sans", "bold", "italic", "./assets/liberation-sans-bold-italic.ttf"],
      ["Latin Modern Sans", "normal", "normal", "./assets/latin-modern-sans-regular.otf"],
      ["Latin Modern Sans", "bold", "normal", "./assets/latin-modern-sans-bold.otf"],
      ["Latin Modern Sans", "normal", "italic", "./assets/latin-modern-sans-oblique.otf"],
      ["Latin Modern Sans", "bold", "italic", "./assets/latin-modern-sans-boldoblique.otf"],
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
    expect(ruleBody('[data-editor-font="alte-haas-grotesk"]')).toContain(
      '--font-wysiwyg: "Alte Haas Grotesk", var(--font-prose);',
    );
    expect(ruleBody('[data-editor-font="liberation-sans"]')).toContain(
      '--font-wysiwyg: "Liberation Sans", var(--font-prose);',
    );
    expect(ruleBody('[data-editor-font="latin-modern-sans"]')).toContain(
      '--font-wysiwyg: "Latin Modern Sans", var(--font-prose);',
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

  describe("the paper behind the text", () => {
    const sheets = ['.edit-panel:not([data-mode="raw"]) .edit-sheet', '.edit-panel[data-mode="raw"] .cm-content'];
    const rule = (pseudo: string): string => ruleBody(sheets.map((sheet) => sheet + pseudo).join(",\n"));
    const wysiwygRule = (pseudo: string): string => ruleBody(`${sheets[0]}${pseudo}`);

    it("is part of what scrolls in both modes, so its borders move with the text", () => {
      expect(rule("")).toContain("position: relative");
      expect(rule("")).toContain("min-height: 100%");
      expect(rule("::after")).toContain("position: absolute");
      expect(ruleBody("\n.edit-scroll")).not.toMatch(/border|background/);
    });

    it("tiles the halftone picture under a half-opaque shade that stays still, from white to a subtle grey", () => {
      const paper = wysiwygRule("::after");
      expect(paper).toMatch(
        /linear-gradient\(\s*to bottom right,\s*color-mix\(in srgb, var\(--color-paper-lit\) 50%, transparent\) 15%,\s*color-mix\(in srgb, var\(--color-paper-shaded\) 50%, transparent\) 85%\s*\),\s*url\("\.\/assets\/stain_halftone_tile_25\.jpg"\)/,
      );
      expect(paper).toContain("background-attachment: fixed, scroll");
      expect(palette).toContain("--color-paper-lit: var(--white);");
      expect(palette).toContain("--color-paper-shaded: var(--accent-stone);");
    });

    it("is inset in very light ochre, by 4px at the top and left, and 5px at the right and bottom, which the shadow fits in", () => {
      expect(wysiwygRule("::before")).toContain("inset: 4px 5px 5px 4px;");
      expect(palette).toMatch(/--shadow-paper: 2px 2px 2px /);
      expect(ruleBody("\n.edit-panel")).toContain("background: var(--accent-very-light-ochre)");
    });

    it("is plain white in raw mode, without the uneven line or the shadow", () => {
      expect(ruleBody(`}\n\n${sheets[1]}::after`).trim()).toBe("background: var(--white);");
      expect(css).not.toContain(`${sheets[1]}::before`);
    });

    it("indents the later rows of a wrapped raw line, so that each line of the file starts further left", () => {
      const line = ruleBody(".edit-panel .cm-editor .cm-line");
      expect(line).toContain("padding-left: calc(6px + 2ch)");
      expect(line).toContain("text-indent: -2ch");
    });

    it("moves a raw attribute to the next row whole, unless it is wider than a row", () => {
      const attribute = ruleBody(".edit-panel .cm-editor .raw-attribute");
      expect(attribute).toContain("display: inline-block");
      expect(attribute).toContain("max-width: 100%");
      expect(attribute).toContain("white-space: pre-wrap");
    });

    it("has the margin's colour behind the raw line numbers, which stand in it", () => {
      expect(ruleBody(".edit-panel .cm-editor .cm-gutters")).toContain("background: var(--accent-very-light-ochre)");
    });

    it("has a mid grey border, an uneven grey line outside it, and a shadow", () => {
      expect(rule("::after")).toContain("inset: 5px 6px 6px 5px;");
      expect(rule("::after")).toContain("border: 1px solid var(--neutral-light)");
      expect(wysiwygRule("::before")).toContain('url("./assets/uneven-line.svg")');
      expect(wysiwygRule("::before")).toContain("box-shadow: var(--shadow-paper)");
      expect(existsSync(fileURLToPath(new URL("../src/renderer/assets/uneven-line.svg", import.meta.url)))).toBe(true);
    });
  });

  it("keeps the vertical handles off the edit area, whose scrollbar is at its edge", () => {
    expect(ruleBody('[data-testid="resize-handle-v-left"]')).not.toContain("margin");
    expect(ruleBody('[data-testid="resize-handle-v-right"]')).not.toContain("margin");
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

  it("underlines gerunds and point-of-view problems with one purple squiggle, which a red one overrides", () => {
    const selector = ".edit-panel .word-note,\n.edit-panel .pov-problem";
    expect(resolvedRuleBody(selector)).toContain("text-decoration: underline wavy #5740b0");
    expect(ruleBody(selector)).not.toContain("background");
    expect(css).toContain(".edit-panel .ProseMirror .proofreading-warning {");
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

  it("draws the chapter bar and its tabs in ochre, with only the selected tab standing out from the bar", () => {
    const ochre = (name: string): string => `background: var(--accent-${name}-ochre)`;
    expect(ruleBody(".chapter-bar")).toContain(ochre("very-light"));
    expect(ruleBody(".chapter-tab")).toContain(ochre("very-light"));
    expect(ruleBody(".chapter-tab:hover:not(:disabled)")).toContain(ochre("light"));
    expect(ruleBody('.chapter-tab[aria-selected="true"]')).toContain(ochre("light-bright"));
  });

  it("has a very-light variant of every light-bright accent", () => {
    const names = (variant: string): string[] => Array.from(palette.matchAll(new RegExp(`--accent-${variant}-(\\w+):`, "g")), (match) => match[1]);
    expect(names("very-light")).toHaveLength(12);
    expect(names("very-light")).toEqual(names("light-bright"));
  });

  it("draws the menu bar's icon buttons without a box until the pointer is over them", () => {
    expect(ruleBody(".save-button,\n.word-frequency-restore")).toContain("background: none");
    expect(ruleBody(".save-button:hover,\n.word-frequency-restore:hover")).toContain("background: var(--surface-warm)");
  });

  it("draws the tab icons at 1.25 times the 14px they had in the menu bar", () => {
    expect(ruleBody(".chapter-tab .mode-icon")).toContain("font-size: 17.5px");
  });

  it("keeps the chapter bar one line high, however long the title", () => {
    expect(ruleBody(".chapter-bar")).toContain("flex: none");
    const identity = ruleBody(".chapter-header__identity");
    expect(identity).toContain("white-space: nowrap");
    expect(identity).toContain("text-overflow: ellipsis");
  });

  it("hides the search bar in the preview, which its `display: flex` would otherwise prevent", () => {
    expect(ruleBody(".editor-search[hidden]")).toContain("display: none");
  });

  it("leaves the chapter bar usable while the text is frozen", () => {
    expect(ruleBody(".edit-panel.is-busy > :not(.chapter-bar)")).toContain("pointer-events: none");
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
