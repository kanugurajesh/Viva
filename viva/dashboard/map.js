// The trust map: who hired whom, and which of those jobs gave trust.
// Agents that a chain of trusted links joins to a teacher stand on the left. Everyone else is
// on an island of their own, however much they praise each other.

import { h, svg } from "./dom.js";

const HEIGHT = 400;
const NARROWEST = 620;
const BENDS = [16, -60, 60, -110, 110];
const FEW = 8; // with more than this in the ring, names would overlap
let mapsDrawn = 0;
const TICK = "M-11 1 L-4 9 L12 -9";
const KINDS = {
  trusted: "Gave trust",
  none: "Gave none, or not accepted yet",
  failed: "Proven bad work",
};

export const mapWidth = (space) => Math.max(NARROWEST, Math.min(1240, Math.floor(space / 40) * 40));

export function trustMap({ people, links }, width) {
  const prefix = `map${++mapsDrawn}`; // two maps can be on the page, and ids must differ
  const teachers = people.filter((person) => person.is_teacher);
  const joined = people.filter((person) => person.steps !== null);
  const island = people.filter((person) => person.steps === null);
  const columns = Math.max(0, ...joined.map((person) => person.steps)) + 1;
  const edge = island.length ? Math.min(width * 0.62, 70 + columns * 190) : width;
  const places = new Map([...placeColumns(joined, columns, edge), ...placeIsland(island, links, edge, width)]);
  const name = Object.fromEntries(people.map((person) => [person.id, person.name]));
  const drawn = links.filter((link) => places.has(link.from) && places.has(link.to));

  const picture = svg(
    "svg",
    { viewBox: `0 0 ${width} ${HEIGHT}`, role: "img", "aria-label": inWords(joined.length - teachers.length, island.length) },
    svg("defs", {}, Object.keys(KINDS).map((kind) => arrowhead(kind, prefix))),
    island.length ? shore(edge, width) : null,
    drawn.map((link) => line(link, places, name, prefix)),
    people.map((person) => dot(person, places.get(person.id))),
  );
  return [
    h("div", { class: "map-paper", tabindex: 0, role: "group", "aria-label": "Trust map" }, picture),
    h("ul", { class: "map-key" }, Object.entries(KINDS).map(([kind, text]) => h("li", {}, sample(kind), text))),
    links.length ? asList(links, name) : null,
  ];
}

const inWords = (joined, island) =>
  `Map of who hired whom. ${joined} ${joined === 1 ? "agent is" : "agents are"} joined to a teacher by trusted links, and ${island} ${island === 1 ? "is" : "are"} not. The list below has the details.`;

// Where everyone stands

function placeColumns(joined, columns, edge) {
  return joined.map((person) => {
    const column = joined.filter((other) => other.steps === person.steps);
    const x = columns === 1 ? edge / 2 : 80 + (person.steps * (edge - 170)) / (columns - 1);
    const y = (HEIGHT * (column.indexOf(person) + 1)) / (column.length + 1) - 10;
    return [person.id, { x, y, r: 26, named: true }];
  });
}

// The most often hired agent goes in the middle, with the others in a ring around it.
function placeIsland(island, links, left, right) {
  const x = (left + right) / 2;
  const hires = (person) => links.filter((link) => link.to === person.id).reduce((sum, link) => sum + link.jobs, 0);
  const most = Math.max(0, ...island.map(hires));
  const centre = island.length > 3 && most ? island.find((person) => hires(person) === most) : null;
  const ring = island.filter((person) => person !== centre);
  const crowded = ring.length > FEW;
  const y = HEIGHT / 2 + (crowded ? 14 : 4);
  const r = ring.length > 2 * FEW ? 9 : crowded ? 19 : 26;
  const places = ring.map((person, index) => {
    if (ring.length === 1) return [person.id, { x, y, r, named: true }];
    const angle = (2 * Math.PI * index) / ring.length - Math.PI / 2;
    const across = (right - left) / 2 - (crowded ? 40 : 76);
    return [person.id, { x: x + across * Math.cos(angle), y: y + (HEIGHT / 2 - (crowded ? 58 : 74)) * Math.sin(angle), r, named: !crowded }];
  });
  return centre ? [...places, [centre.id, { x, y, r: 26, named: true }]] : places;
}

// Drawing

function shore(edge, width) {
  return [
    svg("rect", { class: "island", x: edge, y: 8, width: width - edge - 8, height: HEIGHT - 16, rx: 14 }),
    svg("text", { class: "island-name", x: edge + 16, y: 32 }, "No trusted link to a teacher"),
  ];
}

const kindOf = (link) => (link.trusted ? "trusted" : link.failed ? "failed" : "none");

function line(link, places, name, prefix) {
  const [from, to] = [places.get(link.from), places.get(link.to)];
  const [dx, dy] = [to.x - from.x, to.y - from.y];
  const length = Math.hypot(dx, dy) || 1;
  // A slight bend, so that two agents who hired each other get two lines. It bends further if it
  // would run behind somebody else, and look as if they did the hiring.
  const others = [...places.values()].filter((place) => place !== from && place !== to);
  const bends = BENDS.map((by) => ({ x: (from.x + to.x) / 2 - (dy / length) * by, y: (from.y + to.y) / 2 + (dx / length) * by }));
  const bend = bends.find((through) => isClear(from, through, to, others)) ?? bends[0];
  const start = towards(from, bend, from.r + 2);
  const end = towards(to, bend, to.r + 9);
  const kind = kindOf(link);
  const room = length > from.r + to.r + 14; // neighbours that touch have no space for an arrowhead
  return svg(
    "path",
    { class: `link ${kind}`, d: `M${start} Q${bend.x},${bend.y} ${end}`, "marker-end": room && `url(#${prefix}-${kind})` },
    svg("title", {}, `${name[link.from]} hired ${name[link.to]}. ${outcome(link)}`),
  );
}

// Does this curve stay away from everybody else?
function isClear(from, bend, to, others) {
  for (let t = 0.05; t < 1; t += 0.05) {
    const at = (axis) => (1 - t) ** 2 * from[axis] + 2 * t * (1 - t) * bend[axis] + t ** 2 * to[axis];
    if (others.some((other) => Math.hypot(at("x") - other.x, at("y") - other.y) < other.r + 8)) return false;
  }
  return true;
}

function towards(from, to, distance) {
  const length = Math.hypot(to.x - from.x, to.y - from.y) || 1;
  return `${from.x + ((to.x - from.x) * distance) / length},${from.y + ((to.y - from.y) * distance) / length}`;
}

function arrowhead(kind, prefix) {
  const shape = { id: `${prefix}-${kind}`, class: `arrow ${kind}`, viewBox: "0 0 10 10", refX: 5, refY: 5, markerWidth: 11, markerHeight: 11, markerUnits: "userSpaceOnUse", orient: "auto" };
  return svg("marker", shape, svg("path", { d: "M0 0 L10 5 L0 10 z" }));
}

function dot(person, { x, y, r, named }) {
  return svg(
    "g",
    { class: `person ${person.is_teacher ? "teacher" : person.steps === null ? "apart" : ""}`, transform: `translate(${x} ${y})` },
    svg("title", {}, person.is_teacher ? person.name : `${person.name}, trust ${person.score}`),
    svg("circle", { r }),
    person.is_teacher ? svg("path", { d: TICK }) : null,
    named && !person.is_teacher ? svg("text", { class: "person-score", y: r * 0.32, "font-size": r * 0.88 }, String(person.score)) : null,
    named ? svg("text", { class: "person-name", y: r + 19 }, person.name) : null,
  );
}

const sample = (kind) =>
  svg("svg", { viewBox: "0 0 44 12", "aria-hidden": "true" }, svg("path", { class: `link ${kind}`, d: "M1 6 H43" }));

// The same facts as text

const outcome = (link) => {
  const parts = [];
  if (link.trusted) parts.push(`${link.trusted} gave trust`);
  if (link.failed) parts.push(`${link.failed} proven bad`);
  const rest = link.jobs - link.trusted - link.failed;
  if (rest) parts.push(`${rest} gave none`);
  return `${link.jobs} ${link.jobs === 1 ? "job" : "jobs"}: ${parts.join(", ")}`;
};

function asList(links, name) {
  return h(
    "details",
    {},
    h("summary", {}, "Show as a list"),
    h(
      "table",
      {},
      h("thead", {}, h("tr", {}, h("th", {}, "Who hired"), h("th", {}, "Whom"), h("th", {}, "Result"))),
      h("tbody", {}, links.map((link) => h("tr", {}, h("td", {}, name[link.from]), h("td", {}, name[link.to]), h("td", {}, outcome(link))))),
    ),
  );
}
