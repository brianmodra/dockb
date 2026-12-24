import { describe, expect, it } from "vitest";
import { usageTable } from "../src/renderer/admin/usageTable";
import type { UsageCounts, UsageRow } from "../src/renderer/api/types";

const COUNTS: UsageCounts = {
  calls: 140,
  timed_out: 0,
  input_tokens: 510000,
  cached_tokens: 380000,
  output_tokens: 61000,
  reasoning_tokens: 20000,
};

function row(fields: Partial<UsageRow>): UsageRow {
  return { ...COUNTS, time: null, account_id: null, username: null, purpose: null, model: null, service_tier: null, ...fields };
}

function cells(element: HTMLElement, selector: string): string[][] {
  return [...element.querySelectorAll(selector)].map((line) => [...line.children].map((cell) => cell.textContent ?? ""));
}

describe("usageTable", () => {
  it("has a column for each grouping, then the counts, then the total", () => {
    const table = usageTable(
      {
        rows: [
          row({
            time: "2026-12-24",
            account_id: "a1",
            username: "anna",
            purpose: "pov",
            model: "gpt-x",
            service_tier: "flex",
          }),
        ],
        total: { ...COUNTS, calls: 1140 },
      },
      ["tier", "model", "purpose", "account", "day"],
    );
    expect(cells(table, "thead tr")).toEqual([
      ["Time", "User", "Purpose", "Model", "Tier", "Calls", "Timed out", "Input", "Cached", "Output", "Reasoning"],
    ]);
    expect(cells(table, "tbody tr")).toEqual([
      ["2026-12-24", "anna", "POV", "gpt-x", "Flex", "140", "0", "510,000", "380,000", "61,000", "20,000"],
    ]);
    expect(cells(table, "tfoot tr")).toEqual([["Total", "1,140", "0", "510,000", "380,000", "61,000", "20,000"]]);
    expect(table.querySelector<HTMLTableCellElement>("tfoot th")?.colSpan).toBe(5);
  });

  it("names an erased account, and tells apart two hours of the same name", () => {
    const table = usageTable(
      {
        rows: [
          row({ time: "2026-10-25T02:00+02:00", account_id: "gone" }),
          row({ time: "2026-10-25T02:00+01:00", account_id: "gone" }),
        ],
        total: COUNTS,
      },
      ["account", "hour"],
    );
    expect(cells(table, "tbody tr").map((line) => line.slice(0, 2))).toEqual([
      ["2026-10-25 02:00 +02:00", "Deleted account"],
      ["2026-10-25 02:00 +01:00", "Deleted account"],
    ]);
  });

  it("names each tier, and shows one it does not know as OpenAI names it", () => {
    const rows = ["auto", "default", "flex", "priority"].map((tier) => row({ service_tier: tier }));
    const table = usageTable({ rows, total: COUNTS }, ["tier"]);
    expect(cells(table, "tbody tr").map(([tier]) => tier)).toEqual(["Not known", "Standard", "Flex", "priority"]);
  });

  it("shows the total alone when nothing is grouped", () => {
    const table = usageTable({ rows: [], total: COUNTS }, []);
    expect(cells(table, "tbody tr")).toEqual([]);
    expect(cells(table, "tfoot tr")[0].slice(0, 2)).toEqual(["Total", "140"]);
    expect(cells(table, "thead tr")[0]).toHaveLength(7);
  });

  it("says when there was no usage, instead of a table of zeros", () => {
    const none = { calls: 0, timed_out: 0, input_tokens: 0, cached_tokens: 0, output_tokens: 0, reasoning_tokens: 0 };
    const table = usageTable({ rows: [], total: none }, ["account"]);
    expect(table.textContent).toBe("No usage in this period.");
  });

  it("highlights timed-out calls and explains them only when there are some", () => {
    const quiet = usageTable({ rows: [row({})], total: COUNTS }, ["account"]);
    expect(quiet.querySelector(".usage-timed-out")).toBeNull();
    expect(quiet.textContent).not.toContain("billed");

    const timedOut = usageTable(
      { rows: [row({ timed_out: 2 }), row({})], total: { ...COUNTS, timed_out: 2 } },
      ["account"],
    );
    expect([...timedOut.querySelectorAll(".usage-timed-out")].map((cell) => cell.textContent)).toEqual(["2", "2"]);
    expect(timedOut.textContent).toMatch(/may have billed.*not in the totals/);
  });

  it("shows the first 1,000 rows and says how many it leaves out", () => {
    const rows = Array.from({ length: 1002 }, (_, index) => row({ username: `user-${index}` }));
    const long = usageTable({ rows, total: COUNTS }, ["account"]);
    expect(long.querySelectorAll("tbody tr")).toHaveLength(1000);
    expect(long.textContent).toContain("user-999");
    expect(long.textContent).toMatch(/2 more rows/);

    const whole = usageTable({ rows: rows.slice(0, 1000), total: COUNTS }, ["account"]);
    expect(whole.querySelectorAll("tbody tr")).toHaveLength(1000);
    expect(whole.textContent).not.toMatch(/more row/);
  });

  it("shows a name as text, whatever it contains", () => {
    const table = usageTable({ rows: [row({ username: "<img src=x>" })], total: COUNTS }, ["account"]);
    expect(table.querySelector("img")).toBeNull();
    expect(table.textContent).toContain("<img src=x>");
  });
});
