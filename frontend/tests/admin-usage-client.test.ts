import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiClient } from "../src/renderer/api/client";

function answer(body: unknown): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn<(url: string) => Promise<Response>>(async () => new Response(JSON.stringify(body)));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

const SESSION = {
  user: { username: "brian" },
  password_change_required: false,
  two_factor_enabled: true,
  two_factor_method: "totp",
};

describe("the usage report requests", () => {
  it("asks for what there is to choose from", async () => {
    const fetchMock = answer({ accounts: [], purposes: ["chat"] });
    expect(await new ApiClient("/api").getUsageFilters()).toEqual({ accounts: [], purposes: ["chat"] });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/admin/usage/filters");
  });

  it("sends every choice, in a form that keeps the instants and zone intact", async () => {
    const fetchMock = answer({ rows: [], total: {} });
    await new ApiClient("/api").getUsageReport({
      start: new Date("2026-12-17T05:30:00Z"),
      end: new Date("2026-12-24T05:30:00Z"),
      accountIds: ["a&1", "a2"],
      purposes: ["chat", "pov"],
      groupBy: ["account", "hour"],
      timeZone: "Etc/GMT+10",
    });
    const url = new URL(fetchMock.mock.calls[0][0], "http://localhost");
    expect(url.pathname).toBe("/api/admin/usage");
    expect([...url.searchParams]).toEqual([
      ["start", "2026-12-17T05:30:00.000Z"],
      ["end", "2026-12-24T05:30:00.000Z"],
      ["time_zone", "Etc/GMT+10"],
      ["account_id", "a&1"],
      ["account_id", "a2"],
      ["purpose", "chat"],
      ["purpose", "pov"],
      ["group_by", "account"],
      ["group_by", "hour"],
    ]);
  });
});

describe("whether the session is an administrator's", () => {
  it.each([true, false])("reads is_admin %s from every reply that carries a session", async (is_admin) => {
    const api = new ApiClient("/api");
    answer({ ...SESSION, is_admin });
    expect((await api.getMe()).isAdmin).toBe(is_admin);
    expect(await api.loginWithPassword("brian", "x")).toMatchObject({ isAdmin: is_admin });
    expect((await api.verifyTwoFactor("c", "1")).isAdmin).toBe(is_admin);
  });
});
