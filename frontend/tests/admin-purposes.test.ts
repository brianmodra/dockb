import { describe, expect, it } from "vitest";
import { purposeName } from "../src/renderer/admin/purposes";

describe("purposeName", () => {
  it("names the two kinds of call that index passages", () => {
    expect(purposeName("passage-index")).toBe("Passage index");
    expect(purposeName("passage-embedding")).toBe("Passage embedding");
  });

  it("names the scoring of how characters speak", () => {
    expect(purposeName("voice")).toBe("Voice");
  });
});
