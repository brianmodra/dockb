import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { periodRange, type Period } from "../src/renderer/admin/period";

const NOW = new Date("2026-12-24T05:30:00Z");

function iso(period: Period, now = NOW): string[] {
  const range = periodRange(period, now);
  if ("problem" in range) {
    throw new Error(range.problem);
  }
  return [range.start.toISOString(), range.end.toISOString()];
}

let zoneBefore: string | undefined;
beforeEach(() => {
  zoneBefore = process.env.TZ;
  process.env.TZ = "Australia/Brisbane";
});
afterEach(() => {
  if (zoneBefore === undefined) {
    delete process.env.TZ;
  } else {
    process.env.TZ = zoneBefore;
  }
});

describe("periodRange", () => {
  it("covers a date from local midnight to the next", () => {
    expect(iso({ kind: "date", date: "2026-12-24" })).toEqual(["2026-12-23T14:00:00.000Z", "2026-12-24T14:00:00.000Z"]);
  });

  it.each([
    ["2026-03-29", "2026-03-28T23:00:00.000Z", "2026-03-29T22:00:00.000Z"],
    ["2026-10-25", "2026-10-24T22:00:00.000Z", "2026-10-25T23:00:00.000Z"],
  ])("covers the whole of %s, when the clocks change in Berlin", (date, start, end) => {
    process.env.TZ = "Europe/Berlin";
    expect(iso({ kind: "date", date })).toEqual([start, end]);
  });

  it("ends a date at midnight even when its own midnight was skipped", () => {
    process.env.TZ = "Africa/Cairo";
    expect(iso({ kind: "date", date: "2026-04-24" })).toEqual(["2026-04-23T22:00:00.000Z", "2026-04-24T21:00:00.000Z"]);
  });

  it.each([
    [24, "hours", "2026-12-23T05:30:00.000Z"],
    [7, "days", "2026-12-17T05:30:00.000Z"],
    [2, "weeks", "2026-12-10T05:30:00.000Z"],
  ] as const)("goes back %i %s from now", (count, unit, start) => {
    expect(iso({ kind: "last", count, unit })).toEqual([start, NOW.toISOString()]);
  });

  it("counts a day as 24 hours when the clocks change", () => {
    process.env.TZ = "Europe/Berlin";
    const now = new Date("2026-03-29T12:00:00Z");
    expect(iso({ kind: "last", count: 1, unit: "days" }, now)[0]).toBe("2026-03-28T12:00:00.000Z");
  });

  it("goes back one calendar month at the same local time", () => {
    expect(iso({ kind: "last-month" })).toEqual(["2026-11-24T05:30:00.000Z", NOW.toISOString()]);
  });

  it.each([
    ["2026-03-31T05:30:00Z", "2026-02-28T05:30:00.000Z"],
    ["2028-03-30T05:30:00Z", "2028-02-29T05:30:00.000Z"],
    ["2026-01-31T05:30:00Z", "2025-12-31T05:30:00.000Z"],
  ])("a month before %s stays within the earlier month", (now, start) => {
    expect(iso({ kind: "last-month" }, new Date(now))[0]).toBe(start);
  });

  it("reads custom times as local ones", () => {
    expect(iso({ kind: "custom", start: "2026-12-01T09:15", end: "2026-12-01T09:16" })).toEqual([
      "2026-11-30T23:15:00.000Z",
      "2026-11-30T23:16:00.000Z",
    ]);
  });

  it.each<[Period, RegExp]>([
    [{ kind: "date", date: "" }, /choose a date/i],
    [{ kind: "last", count: 0, unit: "days" }, /1 to 9,999/],
    [{ kind: "last", count: 1.5, unit: "days" }, /1 to 9,999/],
    [{ kind: "last", count: NaN, unit: "days" }, /1 to 9,999/],
    [{ kind: "last", count: 10_000, unit: "days" }, /1 to 9,999/],
    [{ kind: "custom", start: "", end: "2026-12-01T09:00" }, /start and an end/i],
    [{ kind: "custom", start: "2026-12-01T09:00", end: "" }, /start and an end/i],
    [{ kind: "custom", start: "2026-12-01T09:00", end: "2026-12-01T09:00" }, /after the start/i],
    [{ kind: "custom", start: "2026-12-02T09:00", end: "2026-12-01T09:00" }, /after the start/i],
  ])("says what is wrong with %j", (period, problem) => {
    expect(periodRange(period, NOW)).toEqual({ problem: expect.stringMatching(problem) });
  });
});
