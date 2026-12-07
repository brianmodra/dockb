const SVG_NS = "http://www.w3.org/2000/svg";

/**
 * Build a Lucide icon from its *paths*. The paths are fixed, trusted constants, and the icon
 * strokes with `currentColor`, so a disabled button greys it.
 */
function createIcon(name: string, paths: string[]): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `${name}-icon`);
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
  for (const d of paths) {
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

export function createSearchIcon(): SVGSVGElement {
  const svg = createIcon("search", ["m21 21-4.34-4.34"]);
  const lens = document.createElementNS(SVG_NS, "circle");
  lens.setAttribute("cx", "11");
  lens.setAttribute("cy", "11");
  lens.setAttribute("r", "8");
  svg.append(lens);
  return svg;
}

export function createChevronUpIcon(): SVGSVGElement {
  return createIcon("chevron-up", ["m18 15-6-6-6 6"]);
}

export function createChevronDownIcon(): SVGSVGElement {
  return createIcon("chevron-down", ["m6 9 6 6 6-6"]);
}

export function createXIcon(): SVGSVGElement {
  return createIcon("x", ["M18 6 6 18", "m6 6 12 12"]);
}

export function createListOrderedIcon(): SVGSVGElement {
  return createIcon("list-ordered", [
    "M10 12h11",
    "M10 18h11",
    "M10 6h11",
    "M4 10h2",
    "M4 6h1v4",
    "M6 18H4c0-1 2-2 2-3s-1-1.5-2-1",
  ]);
}
