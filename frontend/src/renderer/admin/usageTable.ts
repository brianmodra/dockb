import type { UsageCounts, UsageGrouping, UsageReport, UsageRow } from "../api/types";
import { purposeName } from "./purposes";
import { tierName } from "./tiers";

export const MOST_ROWS_SHOWN = 1000;

interface GroupColumn {
  title: string;
  groupings: UsageGrouping[];
  text: (row: UsageRow) => string;
}

const GROUP_COLUMNS: GroupColumn[] = [
  { title: "Time", groupings: ["hour", "day", "month"], text: (row) => readableTime(row.time ?? "") },
  { title: "User", groupings: ["account"], text: (row) => row.username ?? "Deleted account" },
  { title: "Purpose", groupings: ["purpose"], text: (row) => purposeName(row.purpose ?? "") },
  { title: "Model", groupings: ["model"], text: (row) => row.model ?? "" },
  { title: "Tier", groupings: ["tier"], text: (row) => tierName(row.service_tier ?? "") },
];

const COUNT_COLUMNS: { title: string; field: keyof UsageCounts }[] = [
  { title: "Calls", field: "calls" },
  { title: "Timed out", field: "timed_out" },
  { title: "Input", field: "input_tokens" },
  { title: "Cached", field: "cached_tokens" },
  { title: "Output", field: "output_tokens" },
  { title: "Reasoning", field: "reasoning_tokens" },
];

const NUMBERS = new Intl.NumberFormat("en-US");

/** The table of *report*, whose rows are grouped by *groupBy*, with notes about timed-out calls and rows left out. */
export function usageTable(report: UsageReport, groupBy: UsageGrouping[]): HTMLElement {
  const container = document.createElement("div");
  if (report.total.calls === 0) {
    container.append(note("No usage in this period."));
    return container;
  }

  const groupColumns = GROUP_COLUMNS.filter((column) => column.groupings.some((grouping) => groupBy.includes(grouping)));
  const table = document.createElement("table");
  table.className = "usage-table";

  const titles = table.createTHead().insertRow();
  if (groupColumns.length === 0) {
    titles.append(document.createElement("td"));
  }
  titles.append(...groupColumns.map(({ title }) => heading(title, "col")));
  titles.append(...COUNT_COLUMNS.map(({ title }) => countHeading(title)));

  const body = table.createTBody();
  for (const row of report.rows.slice(0, MOST_ROWS_SHOWN)) {
    const line = body.insertRow();
    for (const column of groupColumns) {
      line.insertCell().textContent = column.text(row);
    }
    addCounts(line, row);
  }

  const totalLine = table.createTFoot().insertRow();
  const totalLabel = heading("Total", "row");
  totalLabel.colSpan = Math.max(1, groupColumns.length);
  totalLine.append(totalLabel);
  addCounts(totalLine, report.total);
  container.append(table);

  const leftOut = report.rows.length - MOST_ROWS_SHOWN;
  if (leftOut > 0) {
    const rows = leftOut === 1 ? "1 more row is" : `${NUMBERS.format(leftOut)} more rows are`;
    container.append(note(`${rows} not shown. The total includes every row.`));
  }
  if (report.total.timed_out > 0) {
    container.append(note("OpenAI may have billed the calls that timed out. Their tokens are not in the totals."));
  }
  return container;
}

/** An hour such as `2026-12-24T09:00+10:00` with its parts spaced out; a day or a month as it is. */
function readableTime(time: string): string {
  return time.replace(/^(.{10})T(.{5})/, "$1 $2 ");
}

function heading(text: string, scope: "col" | "row"): HTMLTableCellElement {
  const cell = document.createElement("th");
  cell.scope = scope;
  cell.textContent = text;
  return cell;
}

function countHeading(text: string): HTMLTableCellElement {
  const cell = heading(text, "col");
  cell.className = "usage-count";
  return cell;
}

function addCounts(line: HTMLTableRowElement, counts: UsageCounts): void {
  for (const { field } of COUNT_COLUMNS) {
    const cell = line.insertCell();
    cell.className = "usage-count";
    cell.classList.toggle("usage-timed-out", field === "timed_out" && counts.timed_out > 0);
    cell.textContent = NUMBERS.format(counts[field]);
  }
}

function note(text: string): HTMLElement {
  const paragraph = document.createElement("p");
  paragraph.className = "usage-note";
  paragraph.textContent = text;
  return paragraph;
}
