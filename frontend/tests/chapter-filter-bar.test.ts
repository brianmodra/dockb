import { afterEach, describe, expect, it, vi } from "vitest";
import { ChapterFilterBar } from "../src/renderer/layout/chapterFilterBar";

afterEach(() => {
  document.body.replaceChildren();
});

function parts(bar: ChapterFilterBar) {
  return {
    method: bar.element.querySelector<HTMLSelectElement>('[data-testid="chapter-filter-method"]')!,
    name: bar.element.querySelector<HTMLInputElement>('[data-testid="chapter-filter-name"]')!,
    button: bar.element.querySelector<HTMLButtonElement>('[data-testid="chapter-filter-apply"]')!,
  };
}

describe("ChapterFilterBar", () => {
  it("offers a blank method, POV, Mentions, Spoken, Voice and Word, a name box and a Filter chapters icon button", () => {
    const bar = new ChapterFilterBar({ onFilter: vi.fn() });
    const { method, name, button } = parts(bar);

    expect(Array.from(method.options).map((option) => [option.value, option.textContent])).toEqual([
      ["", ""],
      ["pov", "POV"],
      ["mentions", "Mentions"],
      ["spoken", "Spoken"],
      ["voice", "Voice"],
      ["word", "Word"],
    ]);
    expect(method.value).toBe("");
    expect(name.value).toBe("");
    expect(button.textContent).toBe("");
    expect(button.title).toBe("Filter chapters");
    expect(button.getAttribute("aria-label")).toBe("Filter chapters");
    expect(button.querySelector("svg.list-filter-icon")).not.toBeNull();
  });

  it("reports the method and the typed name when Filter is pressed", () => {
    const onFilter = vi.fn();
    const bar = new ChapterFilterBar({ onFilter });
    const { method, name, button } = parts(bar);
    method.value = "pov";
    name.value = "Jael";

    button.click();

    expect(onFilter).toHaveBeenCalledWith("pov", "Jael");
  });

  it("ends with an X button that reports no filter", () => {
    const onFilter = vi.fn();
    const bar = new ChapterFilterBar({ onFilter });
    const clear = bar.element.lastElementChild as HTMLButtonElement;
    expect(clear.title).toBe("Clear the filter");
    expect(clear.querySelector("svg.x-icon")).not.toBeNull();
    bar.set("pov", "Jael");

    clear.click();

    expect(onFilter).toHaveBeenCalledWith("", "");
  });

  it("treats Enter in the name box as Filter", () => {
    const onFilter = vi.fn();
    const bar = new ChapterFilterBar({ onFilter });
    const { method, name } = parts(bar);
    method.value = "mentions";
    name.value = "Tobi";

    name.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));

    expect(onFilter).toHaveBeenCalledWith("mentions", "Tobi");
  });

  it("shows what it is set to, and blanks both fields when cleared", () => {
    const bar = new ChapterFilterBar({ onFilter: vi.fn() });
    const { method, name } = parts(bar);

    bar.set("mentions", "Karakas");
    expect([method.value, name.value]).toEqual(["mentions", "Karakas"]);

    bar.clear();
    expect([method.value, name.value]).toEqual(["", ""]);
  });
});
