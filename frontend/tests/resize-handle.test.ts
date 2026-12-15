import { afterEach, describe, expect, it, vi } from "vitest";
import { ResizeHandle } from "../src/renderer/layout/ResizeHandle";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

function mousedown(el: HTMLElement, x: number, y: number): void {
  el.dispatchEvent(new MouseEvent("mousedown", { clientX: x, clientY: y, bubbles: true }));
}

function mousemove(x: number, y: number): void {
  window.dispatchEvent(new MouseEvent("mousemove", { clientX: x, clientY: y, bubbles: true }));
}

function mouseup(): void {
  window.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
}

describe("ResizeHandle", () => {
  it.each(["vertical", "horizontal"] as const)("renders a %s seam with its grip icon in a button", (orientation) => {
    const handle = new ResizeHandle({ orientation });
    document.body.append(handle.element);
    expect(handle.element.getAttribute("data-testid")).toBe(`resize-handle-${orientation}`);
    const grip = handle.element.querySelector<HTMLButtonElement>("button.resize-grip")!;
    expect(grip.type).toBe("button");
    expect(grip.getAttribute("aria-label")).toBe("Resize panels");
    expect(grip.querySelector(`svg.grip-${orientation}-icon`)).not.toBeNull();
  });

  it("drags when the press lands on the grip button", () => {
    const onDrag = vi.fn();
    const handle = new ResizeHandle({ orientation: "vertical", onDrag });
    document.body.append(handle.element);
    mousedown(handle.element.querySelector<HTMLElement>(".resize-grip")!, 100, 100);
    expect(handle.element.classList.contains("is-dragging")).toBe(true);
    mousemove(140, 100);
    expect(onDrag).toHaveBeenCalledWith(40);
  });

  it("reports horizontal drag deltas as the pointer moves", () => {
    const onDrag = vi.fn();
    const handle = new ResizeHandle({ orientation: "vertical", onDrag });
    document.body.append(handle.element);
    mousedown(handle.element, 100, 100);
    mousemove(140, 100);
    expect(onDrag).toHaveBeenCalledWith(40);
    mousemove(130, 100);
    expect(onDrag).toHaveBeenCalledWith(-10);
  });

  it("reports vertical drag deltas for the horizontal orientation", () => {
    const onDrag = vi.fn();
    const handle = new ResizeHandle({ orientation: "horizontal", onDrag });
    document.body.append(handle.element);
    mousedown(handle.element, 100, 100);
    mousemove(100, 124);
    expect(onDrag).toHaveBeenCalledWith(24);
  });

  it("highlights while a drag is held and releases on mouseup", () => {
    const onDragEnd = vi.fn();
    const handle = new ResizeHandle({ orientation: "vertical", onDragEnd });
    document.body.append(handle.element);
    expect(handle.element.classList.contains("is-dragging")).toBe(false);
    mousedown(handle.element, 0, 0);
    expect(handle.element.classList.contains("is-dragging")).toBe(true);
    mouseup();
    expect(handle.element.classList.contains("is-dragging")).toBe(false);
    expect(onDragEnd).toHaveBeenCalledOnce();
  });

  it("ignores drags that never start on the handle", () => {
    const onDrag = vi.fn();
    new ResizeHandle({ orientation: "vertical", onDrag });
    mousemove(50, 50);
    expect(onDrag).not.toHaveBeenCalled();
  });
});