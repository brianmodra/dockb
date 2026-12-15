import type { Orientation } from "./ResizeHandle";

const SVG_NS = "http://www.w3.org/2000/svg";

const GRIP_DOT_CENTRES: Record<Orientation, [number, number][]> = {
  vertical: [
    [9, 12],
    [9, 5],
    [9, 19],
    [15, 12],
    [15, 5],
    [15, 19],
  ],
  horizontal: [
    [12, 9],
    [19, 9],
    [5, 9],
    [12, 15],
    [19, 15],
    [5, 15],
  ],
};

/**
 * Build the Lucide `grip-vertical` or `grip-horizontal` icon. The icon strokes with
 * `currentColor`, inheriting the button's colour.
 */
export function createGripIcon(orientation: Orientation): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `grip-${orientation}-icon`);
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "1em");
  svg.setAttribute("height", "1em");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");

  for (const [cx, cy] of GRIP_DOT_CENTRES[orientation]) {
    const dot = document.createElementNS(SVG_NS, "circle");
    dot.setAttribute("cx", String(cx));
    dot.setAttribute("cy", String(cy));
    dot.setAttribute("r", "1");
    svg.append(dot);
  }

  return svg;
}
