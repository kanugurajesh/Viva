// The exercise book: everything that happened, with the reason each agent gave.

import { h, mark } from "./dom.js";

const page = document.getElementById("timeline");
const filter = document.getElementById("filter");
const entries = [];
let taskId = null;

const visible = (entry) =>
  filter.value === "all" ||
  (filter.value === "task" && entry.task_id && entry.task_id === taskId) ||
  (filter.value === "cross" && entry.mark === "cross");

export function addEntries(fresh) {
  if (!fresh.length) return;
  entries.push(...fresh);
  const following = page.scrollHeight - page.scrollTop - page.clientHeight < 80;
  page.querySelector(".empty")?.remove();
  page.append(...fresh.filter(visible).map(line));
  if (!page.children.length) showAll();
  if (following) page.scrollTop = page.scrollHeight;
}

// A hidden page cannot scroll, so catch up when the classroom is opened.
export function showLatest() {
  page.scrollTop = page.scrollHeight;
}

export function setTask(id) {
  if (id === taskId) return;
  taskId = id;
  if (filter.value === "task") showAll();
}

export const entriesOf = (id) => entries.filter((entry) => entry.task_id === id);

function showAll() {
  const lines = entries.filter(visible).map(line);
  const nothing = {
    all: "Nothing has happened yet.",
    task: "No task yet. Choose a class to start one.",
    cross: "Nothing has been refused or failed.",
  }[filter.value];
  page.replaceChildren(...(lines.length ? lines : [h("li", { class: "empty soft" }, nothing)]));
  showLatest();
}

function line(entry) {
  const time = new Date(entry.at);
  return h(
    "li",
    { class: "entry" },
    h("time", { datetime: time.toISOString() }, time.toLocaleTimeString("en-GB")),
    h("span", { class: "mark-cell" }, entry.mark ? mark(entry.mark) : null),
    h(
      "div",
      { class: "entry-body" },
      h("p", { class: "entry-text" }, entry.text),
      entry.why ? h("p", { class: "why" }, entry.why) : null,
      entry.ranking.length
        ? h(
            "ul",
            { class: "ranking" },
            entry.ranking.map((candidate) =>
              h(
                "li",
                {},
                mark(candidate.eligible ? "tick" : "cross", candidate.eligible ? "Can be hired" : "Cannot be hired"),
                h("span", {}, `${candidate.name}: ${candidate.reason}`),
              ),
            ),
          )
        : null,
    ),
  );
}

filter.addEventListener("change", showAll);
