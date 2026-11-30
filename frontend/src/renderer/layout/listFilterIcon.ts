const SVG_NS = "http://www.w3.org/2000/svg";

const LIST_FILTER_PATHS = ["M2 5h20", "M6 12h12", "M9 19h6"];

/**
 * Build a Lucide `list-filter` icon. The markup is a fixed, trusted constant, and the
 * icon strokes with `currentColor`, inheriting the button's colour.
 */
export function createListFilterIcon(): SVGSVGElement {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "list-filter-icon");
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

  for (const d of LIST_FILTER_PATHS) {
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }

  return svg;
}
