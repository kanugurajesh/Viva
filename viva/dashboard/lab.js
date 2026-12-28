// The attack lab: the three attacks from the brief, and two a visitor designs.

import { get, post } from "./api.js";
import { chartWidth, trustChart } from "./chart.js";
import { circled, h, mark, renderIfChanged, svg } from "./dom.js";
import { mapWidth, trustMap } from "./map.js";

const view = document.getElementById("page-lab");
const slots = new Map();
let reports = {};

export async function setUpLab(act) {
  const { quiz, signers, reports: earlier } = await get("attacks");
  reports = earlier;
  view.replaceChildren(
    h(
      "div",
      { class: "lab-intro" },
      h("h1", { class: "page-title" }, "Try to cheat"),
      h("p", {}, "Each attack runs on its own fresh network, so your classroom is never harmed. Attackers get the same access as any other agent. When something gets through, the report says so."),
    ),
    attack("impersonation", "Impersonation", "Mallory pretends to be Quiz Author to use its good name.", [], "Run impersonation", () => post("attacks", { name: "impersonation" }), act),
    fakeReviews(act),
    attack("bad-work", "Bad work", "Shady Author behaves until it is trusted, then hands in a wrong answer and calls it finished.", [], "Run bad work", () => post("attacks", { name: "bad-work" }), act),
    yourQuiz(quiz, act),
    yourMessage(signers, act),
  );
}

export async function updateLab(state) {
  const { running, problem } = state.attack;
  for (const [name, slot] of slots) {
    if (slot.wasRunning && running !== name) reports = (await get("attacks")).reports;
    slot.wasRunning = running === name;
    slot.button.disabled = Boolean(running);
    if (slot.report.clientWidth) slot.width = chartWidth(slot.report.clientWidth); // 0 while the page is hidden
    const width = reports[name]?.chart.trust ? slot.width : null;
    renderIfChanged(slot.report, { running: running === name, problem: slot.started && problem, report: reports[name], line: state.hiring_line, width }, (data) => {
      slot.report.classList.toggle("waiting", data.running || !data.report);
      if (data.running) return h("p", { role: "status" }, "Running. Agents are starting up and sitting their exams.");
      if (data.problem) return h("p", {}, data.problem);
      return data.report ? showReport(data.report, name.startsWith("your-"), data.line, width) : h("p", {}, "Not run yet. It takes about 10 seconds.");
    });
  }
}

function attack(name, title, brief, controls, label, start, act) {
  const button = h("button", { type: "button", class: "button" }, label);
  const report = h("div", { class: "report waiting" });
  const slot = { button, report, width: 640, wasRunning: false, started: false };
  slots.set(name, slot);
  button.addEventListener("click", () => {
    for (const other of slots.values()) other.started = other === slot;
    act(start);
  });
  return h("section", { class: "attack", "aria-label": title }, h("div", { class: "attack-brief" }, h("h2", {}, title), h("p", {}, brief), ...controls, button), report);
}

function fakeReviews(act) {
  const count = h("output", { for: "accounts" }, "10");
  const slider = h("input", { id: "accounts", type: "range", min: 2, max: 50, value: 10, oninput: () => (count.textContent = slider.value) });
  const control = h("div", { class: "stack" }, h("label", { for: "accounts" }, "Fake accounts: ", count), slider);
  const start = () => post("attacks", { name: "fake-reviews", accounts: Number(slider.value) });
  return attack("fake-reviews", "Fake reviews", "Mallory opens extra accounts that hire it, praise it and approve its work.", [control], "Run fake reviews", start, act);
}

function yourQuiz(quiz, act) {
  const inputs = quiz.questions.map((question) => h("input", { type: "text", value: question.answer, maxlength: 13, autocomplete: "off" }));
  const control = h(
    "fieldset",
    {},
    h("legend", {}, "Change any answers"),
    h("div", { class: "answers" }, quiz.questions.map((question, index) => h("label", {}, question.expression, inputs[index]))),
  );
  const start = () => post("attacks/your-quiz", { answers: inputs.map((input) => input.value) });
  return attack("your-quiz", "Your turn: hand in a bad quiz", "These answers are all right. Spoil as many as you like, then see whether the Checker notices. It never sees what you typed.", [control], "Hand it in", start, act);
}

function yourMessage(signers, act) {
  const control = h(
    "fieldset",
    {},
    h("legend", {}, "How will you pretend to be Quiz Author?"),
    h(
      "div",
      { class: "choices" },
      Object.entries(signers).map(([value, text], index) => h("label", {}, h("input", { type: "radio", name: "signer", value, checked: index === 0 }), text)),
    ),
  );
  const start = () => post("attacks/your-message", { signer: control.querySelector(":checked").value });
  return attack("your-message", "Your turn: forge a message", "Try to read another agent's jobs by pretending to be it.", [control], "Send the message", start, act);
}

// Reports

const RESULT = { blocked: ["tick", "Blocked"], "GOT THROUGH": ["cross", "Got through"], allowed: ["dash", "Allowed"] };

function showReport(report, yours, line, width) {
  return [
    outcome(report.reputation[0], line), // the attacker always comes first
    h("div", {}, h("h3", {}, yours ? "What you tried" : "What the bad agent tried"), findings(report.steps)),
    report.reputation.length > 1 && h(
      "table",
      {},
      h("thead", {}, h("tr", {}, h("th", {}, "Agent"), h("th", { class: "number" }, "Trust before"), h("th", { class: "number" }, "Trust after"))),
      h(
        "tbody",
        {},
        report.reputation.map(([name, before, after]) => h("tr", {}, h("td", {}, name), h("td", { class: "number" }, String(before)), h("td", { class: "number" }, h("strong", {}, String(after))))),
      ),
    ),
    report.connections.people ? fakeMap(report.connections, width) : null,
    report.stronger.length ? h("div", {}, h("h3", {}, "What still gets through"), findings(report.stronger)) : null,
    ...(report.chart.trust ? [h("div", { class: "stack" }, trustChart(report.chart, width))] : []),
    ...report.notes.map((note) => h("p", {}, note)),
  ].filter(Boolean);
}

// The answer most people want first: did cheating pay?
function outcome([who, before, after], line) {
  const change = after < before ? "lost trust" : after > before ? "gained trust" : "gained nothing";
  const fired = before >= line && after < line ? ", and can no longer be hired" : "";
  return h(
    "div",
    { class: "outcome" },
    h("div", {}, h("p", { class: "outcome-text" }, `${who.replace(" (attacker)", "")} ${change}${fired}.`), h("p", { class: "soft" }, `Trust before and after. An agent needs ${line} to be hired.`)),
    h(
      "div",
      { class: "outcome-scores", role: "img", "aria-label": `Trust went from ${before} to ${after}` },
      h("span", { class: "score before" }, circled(), String(before)),
      svg("svg", { class: "outcome-arrow", viewBox: "0 0 44 20" }, svg("path", { d: "M2 11 C14 7 28 8 41 10 M32 3 L41 10 L33 17" })),
      h("span", { class: "score changed" }, circled(), String(after)),
    ),
  );
}

function fakeMap({ people, links }, width) {
  const working = new Set(links.flatMap((link) => [link.from, link.to]));
  const shown = people.filter((person) => person.is_teacher || working.has(person.id));
  return h(
    "div",
    {},
    h("h3", {}, "Why the praise is worth nothing"),
    h("p", { class: "soft" }, "Mallory is in the middle, with its fake accounts around it. No blue line joins them to the teacher, so they have no trust to pass on."),
    h("div", { class: "map-body" }, trustMap({ people: shown, links }, mapWidth(width))),
  );
}

function findings(steps) {
  return h(
    "ul",
    { class: "findings" },
    steps.map((step) => {
      const [kind, label] = RESULT[step.label];
      return h("li", {}, mark(kind, ""), h("div", {}, h("p", {}, h("span", { class: "finding-label" }, `${label}. `), step.tried), h("p", { class: "soft" }, step.response)));
    }),
  );
}
