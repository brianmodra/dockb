import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mountAdminPage } from "../src/renderer/admin/adminPage";
import { ApiClient } from "../src/renderer/api/client";
import { setUnauthorizedHandler } from "../src/renderer/api/http";

const NOW = new Date("2026-12-24T05:30:00Z");
const COUNTS = { calls: 3, timed_out: 0, input_tokens: 10, cached_tokens: 0, output_tokens: 5, reasoning_tokens: 0 };

type Answer = { status?: number; body: unknown } | Promise<{ status?: number; body: unknown }>;

let me: Answer;
let filters: Answer;
let report: (url: URL) => Answer;
let requests: URL[];
let reload: ReturnType<typeof vi.fn>;
let root: HTMLElement;

function session(username: string, is_admin: boolean): Answer {
  return {
    body: { user: { username }, password_change_required: false, two_factor_enabled: true, two_factor_method: "totp", is_admin },
  };
}

function reportNaming(username: string): Answer {
  const row = { ...COUNTS, time: null, account_id: "a1", username, purpose: null, model: null, service_tier: null };
  return { body: { rows: [row], total: COUNTS } };
}

beforeEach(() => {
  me = session("brian", true);
  filters = {
    body: {
      accounts: [
        { id: "a1", username: "anna", deleted: false },
        { id: "a2", username: "ben", deleted: true },
      ],
      purposes: ["chat", "mention-judge", "brand-new"],
    },
  };
  report = () => reportNaming("anna");
  requests = [];
  reload = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (address: string) => {
      const url = new URL(address, "http://localhost");
      requests.push(url);
      const answers: Record<string, () => Answer> = {
        "/api/auth/me": () => me,
        "/api/auth/login/password": () => me,
        "/api/admin/usage/filters": () => filters,
        "/api/admin/usage": () => report(url),
      };
      const { status = 200, body } = await answers[url.pathname]();
      return new Response(JSON.stringify(body), { status });
    }),
  );
  root = document.createElement("div");
  document.body.replaceChildren(root);
});

afterEach(() => {
  setUnauthorizedHandler(null);
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

function mount(): Promise<void> {
  return mountAdminPage(root, new ApiClient("/api"), { now: () => NOW, reload });
}

function find<T extends HTMLElement = HTMLElement>(testid: string): T {
  const element = document.querySelector<T>(`[data-testid="${testid}"]`);
  if (element === null) {
    throw new Error(`no ${testid} in ${document.body.innerHTML}`);
  }
  return element;
}

function choose(testid: string, value: string): void {
  const control = find<HTMLInputElement>(testid);
  control.value = value;
  control.dispatchEvent(new Event("change", { bubbles: true }));
}

function reports(): URL[] {
  return requests.filter((url) => url.pathname === "/api/admin/usage");
}

function lastReport(): URLSearchParams {
  return reports()[reports().length - 1].searchParams;
}

async function settle(): Promise<void> {
  for (let turn = 0; turn < 10; turn += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

async function signIn(): Promise<void> {
  find<HTMLInputElement>("sign-in-username").value = "someone";
  find<HTMLInputElement>("sign-in-password").value = "secret";
  find<HTMLFormElement>("sign-in-form").dispatchEvent(new Event("submit", { cancelable: true }));
  await settle();
}

describe("the admin page", () => {
  it("opens on the last 7 days of everyone's usage, by user", async () => {
    await mount();
    expect([...lastReport()]).toEqual([
      ["start", "2026-12-17T05:30:00.000Z"],
      ["end", "2026-12-24T05:30:00.000Z"],
      ["time_zone", Intl.DateTimeFormat().resolvedOptions().timeZone],
      ["group_by", "account"],
    ]);
    expect(find("usage-report").textContent).toContain("anna");
    expect(root.textContent).toContain("Signed in: brian");
    expect(find("usage-time-zone").textContent).toContain(Intl.DateTimeFormat().resolvedOptions().timeZone);
  });

  it("links back to the editor", async () => {
    await mount();
    expect(find<HTMLAnchorElement>("back-to-editor").getAttribute("href")).toBe("./");
  });

  it("limits the report to the chosen users and purposes, and to all again when none is chosen", async () => {
    await mount();
    find("usage-users-a1").click();
    find("usage-users-a2").click();
    find("usage-purposes-mention-judge").click();
    await settle();
    expect(lastReport().getAll("account_id")).toEqual(["a1", "a2"]);
    expect(lastReport().getAll("purpose")).toEqual(["mention-judge"]);
    expect(find("usage-users-summary").textContent).toBe("Users: anna, ben (deleted)");
    expect(find("usage-purposes-summary").textContent).toBe("Purposes: Mention judge");

    find("usage-users-a1").click();
    find("usage-users-a2").click();
    await settle();
    expect(lastReport().getAll("account_id")).toEqual([]);
    expect(find("usage-users-summary").textContent).toBe("Users: All");
  });

  it("offers a purpose it has no name for", async () => {
    await mount();
    expect(find("usage-purposes-brand-new").closest("label")?.textContent).toBe("brand-new");
  });

  it("groups by what is ticked and by one unit of time", async () => {
    await mount();
    find("usage-group-account").click();
    find("usage-group-purpose").click();
    find("usage-group-model").click();
    find("usage-group-tier").click();
    choose("usage-group-time", "day");
    await settle();
    expect(lastReport().getAll("group_by")).toEqual(["purpose", "model", "tier", "day"]);
  });

  it("asks for every kind of period", async () => {
    await mount();
    choose("usage-period", "last-24-hours");
    expect(lastReport().get("start")).toBe("2026-12-23T05:30:00.000Z");
    choose("usage-period", "last-month");
    expect(lastReport().get("start")).toBe("2026-11-24T05:30:00.000Z");
    choose("usage-period", "last");
    choose("usage-period-count", "2");
    choose("usage-period-unit", "weeks");
    expect(lastReport().get("start")).toBe("2026-12-10T05:30:00.000Z");
    choose("usage-period", "date");
    choose("usage-period-date", "2026-12-01");
    expect(lastReport().get("start")).toBe(new Date("2026-12-01T00:00").toISOString());
    choose("usage-period", "custom");
    choose("usage-period-start", "2026-12-01T09:15");
    choose("usage-period-end", "2026-12-02T10:45");
    expect(lastReport().get("start")).toBe(new Date("2026-12-01T09:15").toISOString());
    expect(lastReport().get("end")).toBe(new Date("2026-12-02T10:45").toISOString());
  });

  it("shows only the fields the chosen period needs", async () => {
    await mount();
    expect(find("usage-period-date").closest<HTMLElement>("[hidden]")).not.toBeNull();
    choose("usage-period", "date");
    expect(find("usage-period-date").closest("[hidden]")).toBeNull();
    expect(find("usage-period-start").closest("[hidden]")).not.toBeNull();
  });

  it("says what is wrong with a period, asks for nothing and shows no old numbers", async () => {
    await mount();
    choose("usage-period", "last");
    await settle();
    const asked = reports().length;
    choose("usage-period-count", "0");
    await settle();
    expect(reports()).toHaveLength(asked);
    expect(find("usage-status").textContent).toContain("1 to 9,999");
    expect(find("usage-report").textContent).toBe("");
  });

  it("asks again on Refresh", async () => {
    await mount();
    find("usage-refresh").click();
    await settle();
    expect(reports()).toHaveLength(2);
  });

  it("shows the reply to the latest request, whatever order they arrive in", async () => {
    await mount();
    let answerFirst: (answer: { body: unknown }) => void = () => {};
    report = () => new Promise((resolve) => (answerFirst = resolve));
    find("usage-refresh").click();
    report = () => reportNaming("newest");
    find("usage-refresh").click();
    await settle();
    answerFirst((await reportNaming("oldest")) as { body: unknown });
    await settle();
    expect(find("usage-report").textContent).toContain("newest");
    expect(find("usage-report").textContent).not.toContain("oldest");
  });

  it("does not let a late reply replace what is wrong with the period", async () => {
    await mount();
    choose("usage-period", "last");
    await settle();
    let answerLate: (answer: { body: unknown }) => void = () => {};
    report = () => new Promise((resolve) => (answerLate = resolve));
    find("usage-refresh").click();
    choose("usage-period-count", "0");
    answerLate((await reportNaming("late")) as { body: unknown });
    await settle();
    expect(find("usage-report").textContent).toBe("");
    expect(find("usage-status").textContent).toContain("1 to 9,999");
  });

  it("shows a failure in place of the old numbers, and recovers on Refresh", async () => {
    await mount();
    report = () => ({ status: 503, body: { detail: "usage_report_unavailable" } });
    find("usage-refresh").click();
    await settle();
    expect(find("usage-status").textContent).toContain("usage_report_unavailable");
    expect(find("usage-report").textContent).toBe("");
    report = () => reportNaming("anna");
    find("usage-refresh").click();
    await settle();
    expect(find("usage-status").textContent).toBe("");
    expect(find("usage-report").textContent).toContain("anna");
  });

  it("can be tried again when the filters could not be loaded", async () => {
    const working = filters;
    filters = { status: 503, body: { detail: "usage_report_unavailable" } };
    await mount();
    expect(root.textContent).toContain("usage_report_unavailable");
    filters = working;
    find("usage-try-again").click();
    await settle();
    expect(find("usage-report").textContent).toContain("anna");
  });
});

describe("who may see it", () => {
  it("tells someone who is not an administrator, and asks for no usage", async () => {
    me = session("anna", false);
    await mount();
    expect(root.textContent).toContain("Only an administrator can see token usage.");
    expect(find("back-to-editor")).toBeTruthy();
    expect(requests.some((url) => url.pathname.startsWith("/api/admin"))).toBe(false);
  });

  it("takes the report away when the role is removed", async () => {
    await mount();
    report = () => ({ status: 403, body: { detail: "admin_required" } });
    find("usage-refresh").click();
    await settle();
    expect(root.textContent).toContain("Only an administrator can see token usage.");
    expect(document.querySelector("[data-testid='usage-report']")).toBeNull();
  });

  it("asks a visitor to sign in, and offers it again when they cancel", async () => {
    me = { status: 401, body: { detail: "not_authenticated" } };
    const mounted = mount();
    await settle();
    find("sign-in-cancel").click();
    await mounted;
    expect(requests.some((url) => url.pathname.startsWith("/api/admin"))).toBe(false);

    find("usage-sign-in").click();
    await settle();
    me = session("brian", true);
    await signIn();
    expect(find("usage-report").textContent).toContain("anna");
  });

  it("keeps the filters when the same administrator signs in after their session expired", async () => {
    await mount();
    find("usage-users-a1").click();
    await settle();
    me = { status: 401, body: { detail: "not_authenticated" } };
    report = () => ({ status: 401, body: { detail: "not_authenticated" } });
    find("usage-refresh").click();
    await settle();
    me = session("brian", true);
    report = () => reportNaming("anna");
    await signIn();
    expect(lastReport().getAll("account_id")).toEqual(["a1"]);
    expect(find("usage-report").textContent).toContain("anna");
    expect(reload).not.toHaveBeenCalled();
  });

  it("starts afresh when someone else signs in", async () => {
    await mount();
    me = { status: 401, body: { detail: "not_authenticated" } };
    report = () => ({ status: 401, body: { detail: "not_authenticated" } });
    find("usage-refresh").click();
    await settle();
    me = session("carl", true);
    await signIn();
    expect(reload).toHaveBeenCalledOnce();
  });
});

describe("the page's files", () => {
  it("do not load the editor", () => {
    const seen = new Set<string>();
    const packages = new Set<string>();
    const visit = (file: string): void => {
      if (seen.has(file)) {
        return;
      }
      seen.add(file);
      for (const [, name] of readFileSync(file, "utf8").matchAll(/(?:from|import)\s*\(?\s*"([^"]+)"/g)) {
        const target = resolve(dirname(file), `${name}.ts`);
        if (!name.startsWith(".")) {
          packages.add(name);
        } else if (existsSync(target)) {
          visit(target);
        }
      }
    };
    visit(resolve(__dirname, "../src/renderer/admin/index.ts"));
    expect(seen.size).toBeGreaterThan(5);
    expect([...seen].filter((file) => /\/(main|editPanel|leftPanel|layout)\.ts$/.test(file))).toEqual([]);
    expect([...packages].filter((name) => /codemirror|prosemirror|markdown-it/.test(name))).toEqual([]);
  });
});
