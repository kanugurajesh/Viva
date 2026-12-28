// Starts the page and keeps it up to date.

import { notebooks } from "./agents.js";
import { get, post } from "./api.js";
import { renderIfChanged } from "./dom.js";
import { setUpHome } from "./home.js";
import { setUpLab, updateLab } from "./lab.js";
import { loadClasses, showTask } from "./task.js";
import { addEntries, setTask, showLatest } from "./timeline.js";

const REFRESH_MS = 800;
const TITLES = { home: "Viva", classroom: "Classroom, Viva", lab: "Attack lab, Viva", guide: "How to use Viva" };
const find = (id) => document.getElementById(id);
const stopAll = find("stop-all");
const notice = find("notice");
let lastSeen = 0;
let networkStopped = false;
let connectionLost = false;

function say(text, good = false) {
  notice.textContent = text;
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
  find("mode").textContent = state.mode === "live" ? "Live answers from Gemini" : "Recorded Gemini answers";
  stopAll.textContent = networkStopped ? "Resume everything" : "Stop everything";
  stopAll.classList.toggle("stop", !networkStopped);
  stopAll.classList.toggle("go", networkStopped);
  renderIfChanged(find("agents"), { agents: state.agents, hiring_line: state.hiring_line, network_stopped: state.network_stopped }, (data) => notebooks(data, act));
  find("your-turn").hidden = state.task?.status !== "delivered";
  showTask(state, act);
  await updateLab(state);
}

async function keepUpToDate() {
  try {
    await refresh();
    if (connectionLost) say("");
    connectionLost = false;
  } catch (problem) {
    connectionLost = true;
    say(problem.message);
  }
  setTimeout(keepUpToDate, REFRESH_MS);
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
  if (name === "classroom") showLatest();
}

stopAll.addEventListener("click", () => act(() => post(networkStopped ? "resume" : "stop")));
find("check-record").addEventListener("click", () =>
  act(async () => {
    const { problems, entries, receipts } = await get("record");
    if (problems.length) throw new Error(`The record has problems. ${problems.join(". ")}`);
    queueMicrotask(() => say(`The record is sound. All ${entries} entries are unchanged, and all ${receipts} receipts are backed by valid signatures.`, true));
  }),
);
addEventListener("hashchange", () => {
  showView();
  scrollTo(0, 0);
  document.querySelector(".view:not([hidden])").focus({ preventScroll: true });
});

setUpHome();
showView();
try {
  await loadClasses();
  await setUpLab(act);
  keepUpToDate();
} catch (problem) {
  say(problem.message);
}
