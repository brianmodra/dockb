import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AppLayout } from "../src/renderer/layout/layout";

const onPrompt = vi.fn();
let chat: HTMLTextAreaElement;

beforeEach(() => {
  onPrompt.mockClear();
  const layout = new AppLayout({ onPrompt, promptCommandNames: ["/analyse-pov", "/analyse-chapter"] });
  document.body.append(layout.element);
  chat = layout.element.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
});
afterEach(() => {
  document.body.replaceChildren();
});

function press(key: string, init: KeyboardEventInit = {}): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init });
  chat.dispatchEvent(event);
  return event;
}

function type(text: string): void {
  chat.value = text;
  chat.setSelectionRange(text.length, text.length);
  chat.dispatchEvent(new Event("input"));
}

function submit(text: string): void {
  type(text);
  press("Enter");
}

it("puts the last command back in the box, and runs it only on Enter", () => {
  submit("/analyse-pov");

  expect(press("ArrowUp").defaultPrevented).toBe(true);
  expect(chat.value).toBe("/analyse-pov");
  expect(chat.selectionStart).toBe(chat.value.length);
  expect(onPrompt).toHaveBeenCalledTimes(1);

  press("Enter");
  expect(onPrompt.mock.calls).toEqual([["/analyse-pov"], ["/analyse-pov"]]);
  expect(chat.value).toBe("");
});

it("goes further back with each press, and forward again to what was being typed", () => {
  submit("first");
  submit("second");
  submit("second");
  type("a draft");

  press("ArrowUp");
  expect(chat.value).toBe("second");
  press("ArrowUp");
  expect(chat.value).toBe("first");
  press("ArrowUp");
  expect(chat.value).toBe("first");
  press("ArrowDown");
  expect(chat.value).toBe("second");
  press("ArrowDown");
  expect(chat.value).toBe("a draft");
  expect(press("ArrowDown").defaultPrevented).toBe(false);
  expect(chat.value).toBe("a draft");
});

it("leaves the arrows to move between the lines of a longer prompt", () => {
  submit("earlier");
  type("one\ntwo");

  expect(press("ArrowUp").defaultPrevented).toBe(false);
  expect(chat.value).toBe("one\ntwo");

  chat.setSelectionRange(2, 2);
  press("ArrowUp");
  expect(chat.value).toBe("earlier");
});

it("leaves the arrows to an open command list", () => {
  submit("earlier");
  type("/an");

  press("ArrowUp");

  expect(chat.value).toBe("/an");
});

it("does nothing before anything was submitted, or while a modifier is held", () => {
  expect(press("ArrowUp").defaultPrevented).toBe(false);
  submit("earlier");

  press("ArrowUp", { shiftKey: true });

  expect(chat.value).toBe("");
});
