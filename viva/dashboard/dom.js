// Small helpers for building the page. Text always goes in as text, never as HTML, because
// names and reasons are written by agents we do not trust.

const SVG = "http://www.w3.org/2000/svg";

function build(node, properties, children) {
  for (const [name, value] of Object.entries(properties ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export const h = (tag, properties, ...children) =>
  build(document.createElement(tag), properties, children);

export const svg = (tag, properties, ...children) =>
  build(document.createElementNS(SVG, tag), properties, children);

const MARKS = {
  tick: ["M4 14 L10 21 L22 4", "Passed"],
  cross: ["M5 5 L21 21 M21 5 L5 21", "Refused or failed"],
  dash: ["M5 13 L21 13", "Allowed"],
};

export function mark(kind, spoken = MARKS[kind][1]) {
  const label = spoken ? { role: "img", "aria-label": spoken } : { "aria-hidden": "true" };
  return svg("svg", { class: `mark ${kind}`, viewBox: "0 0 26 26", ...label }, svg("path", { d: MARKS[kind][0] }));
}

// A ring drawn in red pen, for putting around a score.
const CIRCLE = "M52 6 C30 -2 6 8 4 28 C2 48 24 56 42 54 C62 52 71 38 67 22 C63 8 46 2 30 5";
export const circled = () => svg("svg", { viewBox: "0 0 72 58", "aria-hidden": "true" }, svg("path", { d: CIRCLE }));

// Replaces the content of a node only when the data behind it has changed.
const shown = new WeakMap();
export function renderIfChanged(node, data, render) {
  const key = JSON.stringify(data);
  if (shown.get(node) === key) return false;
  node.replaceChildren(...[render(data)].flat().filter(Boolean));
  shown.set(node, key);
  return true;
}
