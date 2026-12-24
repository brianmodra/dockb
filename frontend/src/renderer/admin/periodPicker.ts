import { LONGEST_COUNT, type Period, type PeriodUnit } from "./period";

export interface PeriodPicker {
  element: HTMLElement;
  period(): Period;
}

type PeriodChoice = "last-24-hours" | "last-7-days" | "last" | "last-month" | "date" | "custom";

const PERIOD_CHOICES: [PeriodChoice, string][] = [
  ["last-24-hours", "Last 24 hours"],
  ["last-7-days", "Last 7 days"],
  ["last-month", "Last month"],
  ["last", "Last…"],
  ["date", "A date"],
  ["custom", "Custom"],
];

const UNIT_CHOICES: [PeriodUnit, string][] = [
  ["hours", "hours"],
  ["days", "days"],
  ["weeks", "weeks"],
];

/** Chooses a period, starting with the last 7 days; the fields for the others start at usable values around *now*. */
export function periodPicker(now: Date): PeriodPicker {
  const element = document.createElement("div");
  element.className = "usage-period";

  const choice = select("usage-period", "Period", PERIOD_CHOICES);
  choice.value = "last-7-days";

  const count = input("usage-period-count", "How many", "number", "30");
  count.min = "1";
  count.max = String(LONGEST_COUNT);
  const unit = select("usage-period-unit", "Unit", UNIT_CHOICES);
  unit.value = "days";
  const date = input("usage-period-date", "Date", "date", localDateTime(now).slice(0, 10));
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  const start = input("usage-period-start", "Start", "datetime-local", localDateTime(yesterday));
  const end = input("usage-period-end", "End", "datetime-local", localDateTime(now));

  const fields: [PeriodChoice, HTMLElement][] = [
    ["last", group(count, unit)],
    ["date", group(date)],
    ["custom", group(start, "to", end)],
  ];
  const showFields = (): void => {
    for (const [owner, field] of fields) {
      field.hidden = choice.value !== owner;
    }
  };
  showFields();
  choice.addEventListener("change", showFields);

  element.append("Period", choice, ...fields.map(([, field]) => field));
  return {
    element,
    period: () => {
      switch (choice.value as PeriodChoice) {
        case "last-24-hours":
          return { kind: "last", count: 24, unit: "hours" };
        case "last-7-days":
          return { kind: "last", count: 7, unit: "days" };
        case "last-month":
          return { kind: "last-month" };
        case "last":
          return { kind: "last", count: count.value === "" ? NaN : Number(count.value), unit: unit.value as PeriodUnit };
        case "date":
          return { kind: "date", date: date.value };
        case "custom":
          return { kind: "custom", start: start.value, end: end.value };
      }
    },
  };
}

/** *instant* in the form a `datetime-local` box takes, such as `2026-12-24T15:30`. */
function localDateTime(instant: Date): string {
  const two = (number: number): string => String(number).padStart(2, "0");
  const date = `${instant.getFullYear()}-${two(instant.getMonth() + 1)}-${two(instant.getDate())}`;
  return `${date}T${two(instant.getHours())}:${two(instant.getMinutes())}`;
}

export function select(testid: string, label: string, choices: [string, string][]): HTMLSelectElement {
  const element = document.createElement("select");
  element.className = "modal-input";
  element.dataset.testid = testid;
  element.setAttribute("aria-label", label);
  element.append(...choices.map(([value, text]) => new Option(text, value)));
  return element;
}

function input(testid: string, label: string, type: string, value: string): HTMLInputElement {
  const element = document.createElement("input");
  element.className = "modal-input";
  element.dataset.testid = testid;
  element.setAttribute("aria-label", label);
  element.type = type;
  element.value = value;
  return element;
}

function group(...parts: (HTMLElement | string)[]): HTMLElement {
  const element = document.createElement("span");
  element.className = "usage-period-fields";
  element.append(...parts);
  return element;
}
