import { afterEach, describe, expect, it, vi } from "vitest";

import { errorText } from "../src/renderer/api/errorText";
import { ApiError, request } from "../src/renderer/api/http";

afterEach(() => vi.unstubAllGlobals());

const answer = (status: number, body: unknown): void =>
  vi.stubGlobal("fetch", vi.fn(async () => new Response(body === null ? null : JSON.stringify(body), { status })));

describe("export errors in words", () => {
  it.each([
    ["export_refused: no chapters were chosen", "no chapters were chosen"],
    ["chapter_unreadable: Setup 8: its file is missing", "Setup 8: its file is missing"],
    ["duplicate_template_name: Penguin", 'There is already a template named "Penguin"'],
    ["template_not_found: t1", "The template no longer exists"],
    ["export_service_unavailable", "The server cannot export"],
    ["Bad Gateway", "Bad Gateway"],
  ])("turns %s into %s", (detail, words) => {
    expect(errorText(new ApiError(422, detail))).toBe(words);
  });

  it("names each invalid field", async () => {
    answer(422, {
      detail: [
        { loc: ["body", "settings", "page"], msg: "Value error, the margins leave no room for text" },
        { loc: ["body", "name"], msg: "String should have at least 1 character" },
      ],
    });
    const failure = await request("/api/x").catch((error: unknown) => error);
    expect(errorText(failure)).toBe("page: the margins leave no room for text; name: String should have at least 1 character");
  });

  it("accepts an answer without a body", async () => {
    answer(204, null);
    expect(await request("/api/x", { method: "DELETE" })).toBeUndefined();
  });
});
