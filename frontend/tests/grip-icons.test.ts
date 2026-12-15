import { describe, expect, it } from "vitest";
import { createGripIcon } from "../src/renderer/layout/gripIcons";

function dotCentres(icon: SVGSVGElement): string[] {
  return Array.from(icon.querySelectorAll("circle"))
    .map((dot) => `${dot.getAttribute("cx")},${dot.getAttribute("cy")}`)
    .sort();
}

describe("createGripIcon", () => {
  it("builds a Lucide grip-vertical SVG", () => {
    const icon = createGripIcon("vertical");

    expect(icon).toBeInstanceOf(SVGElement);
    expect(icon.getAttribute("class")).toBe("grip-vertical-icon");
    expect(icon.getAttribute("viewBox")).toBe("0 0 24 24");
    expect(icon.getAttribute("aria-hidden")).toBe("true");
    expect(dotCentres(icon)).toEqual(["15,12", "15,19", "15,5", "9,12", "9,19", "9,5"]);
  });

  it("builds a Lucide grip-horizontal SVG", () => {
    const icon = createGripIcon("horizontal");

    expect(icon.getAttribute("class")).toBe("grip-horizontal-icon");
    expect(dotCentres(icon)).toEqual(["12,15", "12,9", "19,15", "19,9", "5,15", "5,9"]);
  });
});
