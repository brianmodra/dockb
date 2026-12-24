/** The period a usage report covers, as the administrator chose it. Dates and times are the browser's local ones. */
export type Period =
  | { kind: "date"; date: string }
  | { kind: "last"; count: number; unit: PeriodUnit }
  | { kind: "last-month" }
  | { kind: "custom"; start: string; end: string };

export type PeriodUnit = "hours" | "days" | "weeks";

/** The instants from *start* up to but not including *end*. */
export interface PeriodRange {
  start: Date;
  end: Date;
}

export const LONGEST_COUNT = 9999;

const HOUR_MS = 3_600_000;
const UNIT_MS: Record<PeriodUnit, number> = { hours: HOUR_MS, days: 24 * HOUR_MS, weeks: 7 * 24 * HOUR_MS };

/** The instants *period* covers when it is *now*, or in words why it covers none. */
export function periodRange(period: Period, now: Date): PeriodRange | { problem: string } {
  switch (period.kind) {
    case "date":
      return wholeDate(period.date);
    case "last":
      if (!Number.isInteger(period.count) || period.count < 1 || period.count > LONGEST_COUNT) {
        return { problem: "Enter a whole number from 1 to 9,999." };
      }
      return { start: new Date(now.getTime() - period.count * UNIT_MS[period.unit]), end: now };
    case "last-month":
      return { start: oneMonthBefore(now), end: now };
    case "custom":
      return between(new Date(period.start), new Date(period.end));
  }
}

function wholeDate(date: string): PeriodRange | { problem: string } {
  const start = new Date(`${date}T00:00`);
  if (Number.isNaN(start.getTime())) {
    return { problem: "Choose a date." };
  }
  const end = new Date(start);
  end.setDate(end.getDate() + 1);
  // A day whose midnight the clocks skip starts later, and the next one must not inherit that hour.
  end.setHours(0, 0, 0, 0);
  return { start, end };
}

function oneMonthBefore(now: Date): Date {
  const start = new Date(now);
  start.setMonth(start.getMonth() - 1);
  const ranPastTheShorterMonth = start.getDate() !== now.getDate();
  if (ranPastTheShorterMonth) {
    start.setDate(0);
  }
  return start;
}

function between(start: Date, end: Date): PeriodRange | { problem: string } {
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
    return { problem: "Choose a start and an end, each with a date and a time." };
  }
  return end > start ? { start, end } : { problem: "The end must be after the start." };
}
