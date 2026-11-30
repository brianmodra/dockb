import { describe, expect, it } from "vitest";
import { createListFilterIcon } from "../src/renderer/layout/listFilterIcon";

describe("createListFilterIcon", () => {
  it("builds a Lucide list-filter SVG", () => {
    const icon = createListFilterIcon();

    expect(icon).toBeInstanceOf(SVGElement);
    expect(icon.tagName.toLowerCase()).toBe("svg");
    expect(icon.getAttribute("class")).toBe("list-filter-icon");
    expect(icon.getAttribute("viewBox")).toBe("0 0 24 24");
    expect(icon.getAttribute("aria-hidden")).toBe("true");
    expect(Array.from(icon.querySelectorAll("path")).map((path) => path.getAttribute("d"))).toEqual([
      "M2 5h20",
      "M6 12h12",
      "M9 19h6",
    ]);
  });
});
