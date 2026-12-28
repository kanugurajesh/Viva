// One line: how much trust a cheat can buy with real work.

import { h, svg } from "./dom.js";

const HEIGHT = 232;
const EDGE = { left: 34, right: 44, top: 14, bottom: 26 };
const HIRING_LINE = 30;

// Drawn at the width it will be shown at, so its text stays readable on a phone.
export const chartWidth = (space) => Math.max(200, Math.min(640, Math.floor(space / 40) * 40));

export function trustChart({ real_jobs_done_by_fakes: jobs, trust }, WIDTH) {
  const last = jobs.length - 1;
  const x = (index) => EDGE.left + (index / last) * (WIDTH - EDGE.left - EDGE.right);
  const y = (value) => HEIGHT - EDGE.bottom - (value / 100) * (HEIGHT - EDGE.top - EDGE.bottom);
  const across = { x1: EDGE.left, x2: WIDTH - EDGE.right };

  const hair = svg("line", { class: "hair", y1: EDGE.top, y2: HEIGHT - EDGE.bottom, visibility: "hidden" });
  const dot = svg("circle", { class: "dot", r: 6, visibility: "hidden" });
  const tip = h("div", { class: "tip", hidden: true });
  let current = 0;

  const show = (index) => {
    current = Math.max(0, Math.min(last, index));
    for (const [name, value] of [["x1", x(current)], ["x2", x(current)], ["visibility", "visible"]]) hair.setAttribute(name, value);
    dot.setAttribute("cx", x(current));
    dot.setAttribute("cy", y(trust[current]));
    dot.setAttribute("visibility", "visible");
    tip.hidden = false;
    tip.textContent = `${jobs[current]} real ${jobs[current] === 1 ? "job" : "jobs"}: trust ${trust[current]} (hiring line ${HIRING_LINE})`;
    const share = x(current) / WIDTH;
    tip.style.left = share > 0.6 ? "auto" : `calc(${share * 100}% + 12px)`;
    tip.style.right = share > 0.6 ? `calc(${(1 - share) * 100}% + 12px)` : "auto";
  };
  const hide = () => {
    hair.setAttribute("visibility", "hidden");
    dot.setAttribute("visibility", "hidden");
    tip.hidden = true;
  };

  const plot = svg(
    "svg",
    {
      viewBox: `0 0 ${WIDTH} ${HEIGHT}`,
      tabindex: 0,
      role: "img",
      "aria-label": `Line chart. The cheat's trust rises from ${trust[0]} with no real jobs to ${trust[last]} after ${jobs[last]}. Use the arrow keys to read each point.`,
      onpointermove: (event) => {
        const box = plot.getBoundingClientRect();
        const at = ((event.clientX - box.left) / box.width) * WIDTH;
        show(Math.round(((at - EDGE.left) / (WIDTH - EDGE.left - EDGE.right)) * last));
      },
      onpointerleave: hide,
      onfocus: () => show(current),
      onblur: hide,
      onkeydown: (event) => {
        const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
        if (!step) return;
        event.preventDefault();
        show(current + step);
      },
    },
    [0, 50, 100].map((value) => [
      svg("line", { class: "grid", ...across, y1: y(value), y2: y(value) }),
      svg("text", { x: EDGE.left - 8, y: y(value) + 4, "text-anchor": "end" }, String(value)),
    ]),
    svg("line", { class: "limit", ...across, y1: y(HIRING_LINE), y2: y(HIRING_LINE) }),
    svg("text", { x: WIDTH - EDGE.right, y: y(HIRING_LINE) + 18, "text-anchor": "end" }, `Hiring line, ${HIRING_LINE}`),
    jobs.filter((count) => count % 5 === 0).map((count) => svg("text", { x: x(count), y: HEIGHT - EDGE.bottom + 18, "text-anchor": "middle" }, String(count))),
    hair,
    svg("polyline", { class: "series", points: trust.map((value, index) => `${x(index)},${y(value)}`).join(" ") }),
    svg("circle", { class: "dot", cx: x(last), cy: y(trust[last]), r: 5 }),
    svg("text", { class: "value", x: x(last) + 11, y: y(trust[last]) + 5 }, String(trust[last])),
    dot,
  );

  return [
    h("h3", {}, "The price of a fake reputation, in trust"),
    h("div", { class: "chart" }, plot, tip),
    h("p", { class: "soft chart-axis" }, "Fakes who each finished one real job for a real teacher"),
    h(
      "details",
      {},
      h("summary", {}, "Show the numbers"),
      h(
        "table",
        {},
        h("thead", {}, h("tr", {}, h("th", { class: "number" }, "Real jobs"), h("th", { class: "number" }, "Trust"))),
        h("tbody", {}, jobs.map((count, index) => h("tr", {}, h("td", { class: "number" }, String(count)), h("td", { class: "number" }, String(trust[index]))))),
      ),
    ),
  ];
}
