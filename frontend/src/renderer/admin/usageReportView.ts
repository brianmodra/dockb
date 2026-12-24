import type { ApiClient } from "../api/client";
import { ApiError } from "../api/http";
import type { UsageFilters, UsageGrouping } from "../api/types";
import { multipleChoice, tickBox } from "./multipleChoice";
import { periodRange } from "./period";
import { periodPicker, select } from "./periodPicker";
import { purposeName } from "./purposes";
import { usageTable } from "./usageTable";

export interface UsageReportView {
  element: HTMLElement;
  /** Ask for the report that the filters describe now. */
  load(): Promise<void>;
}

export interface UsageReportViewOptions {
  now: () => Date;
  /** Told of every failed request; answers whether it dealt with the failure, which is then not shown. */
  onFailure: (error: unknown) => boolean;
}

/** The filters, and below them the report they describe, which is asked for again whenever one changes. */
export function usageReportView(api: ApiClient, filters: UsageFilters, options: UsageReportViewOptions): UsageReportView {
  const timeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  const users = multipleChoice(
    "Users",
    "usage-users",
    filters.accounts.map(({ id, username, deleted }) => ({ value: id, label: deleted ? `${username} (deleted)` : username })),
  );
  const purposes = multipleChoice(
    "Purposes",
    "usage-purposes",
    filters.purposes.map((purpose) => ({ value: purpose, label: purposeName(purpose) })),
  );
  const period = periodPicker(options.now());
  const zone = document.createElement("span");
  zone.className = "usage-note";
  zone.dataset.testid = "usage-time-zone";
  zone.textContent = `Times are in ${timeZone}`;

  const groupings: { grouping: UsageGrouping; box: ReturnType<typeof tickBox> }[] = [
    { grouping: "account", box: tickBox("User", "usage-group-account", true) },
    { grouping: "purpose", box: tickBox("Purpose", "usage-group-purpose", false) },
    { grouping: "model", box: tickBox("Model", "usage-group-model", false) },
    { grouping: "tier", box: tickBox("Tier", "usage-group-tier", false) },
  ];
  const unitOfTime = select("usage-group-time", "Time", [
    ["", "None"],
    ["hour", "Hour"],
    ["day", "Day"],
    ["month", "Month"],
  ]);
  const groupBy = (): UsageGrouping[] => [
    ...groupings.filter(({ box }) => box.input.checked).map(({ grouping }) => grouping),
    ...(unitOfTime.value === "" ? [] : [unitOfTime.value as UsageGrouping]),
  ];

  const refresh = document.createElement("button");
  refresh.type = "button";
  refresh.className = "btn btn--secondary";
  refresh.dataset.testid = "usage-refresh";
  refresh.textContent = "Refresh";

  const status = document.createElement("p");
  status.className = "usage-status";
  status.dataset.testid = "usage-status";
  status.setAttribute("role", "status");
  const report = document.createElement("div");
  report.className = "usage-report";
  report.dataset.testid = "usage-report";

  const showProblem = (problem: string): void => {
    report.replaceChildren();
    report.removeAttribute("aria-busy");
    status.textContent = problem;
  };

  let latestLoad = 0;
  const load = async (): Promise<void> => {
    latestLoad += 1;
    const thisLoad = latestLoad;
    const range = periodRange(period.period(), options.now());
    if ("problem" in range) {
      showProblem(range.problem);
      return;
    }
    const chosenGroups = groupBy();
    report.setAttribute("aria-busy", "true");
    status.textContent = "Loading…";
    try {
      const reply = await api.getUsageReport({
        ...range,
        accountIds: users.chosen(),
        purposes: purposes.chosen(),
        groupBy: chosenGroups,
        timeZone,
      });
      if (thisLoad === latestLoad) {
        showProblem("");
        report.append(usageTable(reply, chosenGroups));
      }
    } catch (error) {
      if (thisLoad === latestLoad) {
        showProblem(options.onFailure(error) ? "" : failureText(error));
      }
    }
  };

  const filterLine = line(users.element, purposes.element, period.element, zone);
  const groupLine = line("Group by", ...groupings.map(({ box }) => box.element), "Time", unitOfTime, refresh);
  filterLine.addEventListener("change", () => void load());
  groupLine.addEventListener("change", () => void load());
  refresh.addEventListener("click", () => void load());

  const element = document.createElement("div");
  element.append(filterLine, groupLine, status, report);
  return { element, load };
}

export function failureText(error: unknown): string {
  const reason = error instanceof ApiError ? error.detail : "The server could not be reached.";
  return `The report could not be loaded: ${reason}`;
}

function line(...parts: (HTMLElement | string)[]): HTMLElement {
  const element = document.createElement("div");
  element.className = "usage-line";
  element.append(...parts);
  return element;
}
