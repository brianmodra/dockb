// @vitest-environment node
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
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

  it("colours the resize grip #a0c9b9", () => {
    expect(resolvedRuleBody(".resize-grip")).toContain("#a0c9b9");
  });

  it("colours the resize grip bars #c7d3c0", () => {
    expect(resolvedRuleBody(".resize-bar")).toContain("#c7d3c0");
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
