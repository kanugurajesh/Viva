// Starts the page and keeps it up to date.

import { notebooks } from "./agents.js";
import { get, post } from "./api.js";
import { h, renderIfChanged } from "./dom.js";
import { setUpHome } from "./home.js";
import { setUpLab, updateLab } from "./lab.js";
import { mapWidth, trustMap } from "./map.js";
import { loadClasses, showTask } from "./task.js";
import { addEntries, setTask, showLatest } from "./timeline.js";

const REFRESH_MS = 800;
const TITLES = { home: "Viva", classroom: "Classroom, Viva", lab: "Attack lab, Viva", guide: "How to use Viva" };
const find = (id) => document.getElementById(id);
const stopAll = find("stop-all");
const notice = find("notice");
const menuButton = find("menu-button");
let lastSeen = 0;
let mapSpace = 1240;
let networkStopped = false;
let connectionLost = false;

function say(text, good = false) {
  find("notice-text").textContent = text;
  notice.classList.toggle("good", good);
  notice.hidden = !text;
}

// Runs something a person asked for, shows any problem, then refreshes at once.
async function act(work) {
  try {
    say("");
    await work();
    await refresh();
  } catch (problem) {
    say(problem.message);
  }
}

async function refresh() {
  const [state, entries] = await Promise.all([get("state"), get(`timeline?after=${lastSeen}`)]);
  // Two refreshes can overlap, so only take entries that are really new.
  const fresh = entries.filter((entry) => entry.seq > lastSeen);
  if (fresh.length) lastSeen = fresh.at(-1).seq;
  setTask(state.task?.job_id ?? null);
  addEntries(fresh);

  networkStopped = state.network_stopped;
  // Narrow windows show only the first word.
  find("mode").replaceChildren(state.mode === "live" ? "Live" : "Recorded", h("span", { class: "mode-more" }, " Gemini answers"));
  stopAll.textContent = networkStopped ? "Resume everything" : "Stop everything";
  stopAll.classList.toggle("stop", !networkStopped);
  stopAll.classList.toggle("go", networkStopped);
  renderIfChanged(find("agents"), { agents: state.agents, hiring_line: state.hiring_line, network_stopped: state.network_stopped }, (data) => notebooks(data, act));
  const map = find("map");
  if (map.clientWidth) mapSpace = mapWidth(map.clientWidth); // 0 while the page is hidden
  renderIfChanged(map, { connections: state.connections, mapSpace }, () => trustMap(state.connections, mapSpace));
  const yourTurn = state.task?.status === "delivered";
  find("your-turn").hidden = !yourTurn;
  menuButton.classList.toggle("has-news", yourTurn);
  menuButton.setAttribute("aria-label", yourTurn ? "Menu. It is your turn in the Classroom" : "Menu");
  showTask(state, act);
  await updateLab(state);
}

async function keepUpToDate() {
  try {
    await refresh();
    if (connectionLost) location.reload(); // it may be a new network, with a new timeline
  } catch (problem) {
    connectionLost = true;
    say(problem.message);
  }
  setTimeout(keepUpToDate, REFRESH_MS);
}

// Only narrow windows show the menu button. Wider ones always show what is in the menu.
function openMenu(open) {
  menuButton.setAttribute("aria-expanded", String(open));
}

// The yellow line slides to a tab that was pressed, but jumps when the tabs themselves move.
function placeTabLine(slide) {
  const line = find("tab-line");
  const tab = document.querySelector(".tabs [aria-current]");
  if (!slide) line.style.transition = "none";
  line.style.transform = `translateX(${tab.offsetLeft}px) scaleX(${tab.offsetWidth / 100})`;
  if (slide) return;
  line.getBoundingClientRect(); // applies the jump before sliding is allowed again
  line.style.transition = "";
}

function showView() {
  const asked = location.hash.slice(1);
  const name = asked in TITLES ? asked : "home";
  document.title = TITLES[name];
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== `page-${name}`;
  for (const link of document.querySelectorAll("[data-view]")) {
    if (link.dataset.view === name) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  placeTabLine(true);
  if (name === "classroom") showLatest();
}

find("notice-close").addEventListener("click", () => say(""));
stopAll.addEventListener("click", () => act(() => post(networkStopped ? "resume" : "stop")));
menuButton.addEventListener("click", () => openMenu(menuButton.getAttribute("aria-expanded") !== "true"));
document.querySelector(".top").addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || menuButton.getAttribute("aria-expanded") !== "true") return;
  openMenu(false);
  menuButton.focus();
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".top")) openMenu(false);
});
// Also when the link leads to the page already on show, which changes no hash.
find("menu").addEventListener("click", (event) => {
  if (event.target.closest("a, button")) openMenu(false);
});
find("check-record").addEventListener("click", () =>
  act(async () => {
    const { problems, entries, receipts } = await get("record");
    if (problems.length) throw new Error(`The record has problems. ${problems.join(". ")}`);
    queueMicrotask(() => say(`The record is sound. All ${entries} entries are unchanged, all ${receipts} receipts are backed by signatures, and every score on show matches them.`, true));
  }),
);
addEventListener("hashchange", () => {
  showView();
  scrollTo(0, 0);
  document.querySelector(".view:not([hidden])").focus({ preventScroll: true });
});

setUpHome();
showView();
// Also runs once at the start. Fonts, the "Your turn" tag and the window can all change the tabs.
const tabSizes = new ResizeObserver(() => placeTabLine(false));
for (const tab of document.querySelectorAll(".tabs a")) tabSizes.observe(tab);
// The top bar stays in view and can take one row or two. Messages stick just below it.
const topBar = document.querySelector(".top");
new ResizeObserver(() => document.documentElement.style.setProperty("--top-height", `${topBar.offsetHeight}px`)).observe(topBar);
try {
  await loadClasses();
  await setUpLab(act);
  keepUpToDate();
} catch (problem) {
  say(problem.message);
}
