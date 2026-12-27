// The notebooks on the shelf, one per agent.

import { get, post } from "./api.js";
import { h, mark, svg } from "./dom.js";

const SKILLS = {
  diagnose_class: "Finding mistakes",
  write_quiz: "Writing quizzes",
  check_quiz: "Checking quizzes",
};
const PERMISSIONS = {
  read_class_results: "read class results",
  hire_agents: "hire agents",
  do_jobs: "do jobs",
};
const CIRCLE = "M52 6 C30 -2 6 8 4 28 C2 48 24 56 42 54 C62 52 71 38 67 22 C63 8 46 2 30 5";

const lastScores = new Map();

export function notebooks({ agents, hiring_line: line, network_stopped: allStopped }, act) {
  return agents.map((agent) => {
    const changed = lastScores.has(agent.agent_id) && lastScores.get(agent.agent_id) !== agent.score;
    lastScores.set(agent.agent_id, agent.score);
    return h(
      "li",
      { class: `notebook ${agent.stopped || agent.revoked || allStopped ? "off" : ""}` },
      h(
        "div",
        { class: "label" },
        h("div", { class: "label-head" }, h("h3", { class: "label-name" }, agent.name), score(agent, changed)),
        h(
          "dl",
          {},
          row("Owner", agent.owner_name),
          row("Good at", agent.skills.map((skill) => SKILLS[skill]).join(", ")),
          row("Allowed to", agent.permissions.map((permission) => PERMISSIONS[permission]).join(", ")),
        ),
        h("p", { class: "says" }, agent.description),
      ),
      h("div", { class: "notebook-foot" }, h("p", { class: "standing" }, standing(agent, line, allStopped)), control(agent, act)),
    );
  });
}

const row = (name, value) => [h("dt", {}, name), h("dd", {}, value)];

function standing(agent, line, allStopped) {
  if (agent.revoked) return "Key revoked by its owner";
  if (agent.stopped) return "Stopped by a person";
  if (allStopped) return "Stopped with the whole network";
  if (agent.score >= line) return "Can be hired";
  return agent.score === 0 ? "Not proven yet, so cannot be hired" : `Below ${line}, so cannot be hired`;
}

function control(agent, act) {
  if (agent.revoked) return null;
  const command = agent.stopped ? "resume" : "stop";
  const label = agent.stopped ? "Resume" : "Stop";
  return h(
    "button",
    {
      type: "button",
      class: `button ${agent.stopped ? "go" : "stop"}`,
      "aria-label": `${label} ${agent.name}`,
      onclick: () => act(() => post(command, { agent_id: agent.agent_id })),
    },
    label,
  );
}

function score(agent, changed) {
  return h(
    "button",
    {
      type: "button",
      class: `score ${changed ? "changed" : ""}`,
      "aria-label": `Trust ${agent.score} out of 100. See how it was earned`,
      title: "See how this was earned",
      onclick: () => showTrust(agent),
    },
    svg("svg", { viewBox: "0 0 72 58", "aria-hidden": "true" }, svg("path", { d: CIRCLE })),
    String(agent.score),
  );
}

async function showTrust(agent) {
  const dialog = document.getElementById("trust");
  const trust = await get(`trust/${agent.agent_id}`);
  const receipts = trust.receipts.toReversed();
  dialog.replaceChildren(
    h("h2", { id: "trust-title" }, `How ${agent.name} got ${trust.score}`),
    h("p", { class: "sum" }, `100 × ${trust.good} ÷ (${trust.good} + 3 × ${trust.bad} + 2) = ${trust.score}`),
    h(
      "p",
      {},
      `Good work counts ${trust.good}: ${trust.good_work} from real jobs and ${trust.good_exams} from exams and hidden tests. `,
      `Bad work counts ${trust.bad}, and weighs three times as much. The 2 keeps newcomers low until they prove themselves.`,
    ),
    receipts.length
      ? h("ul", { class: "findings" }, receipts.map((receipt) => h("li", {}, mark(receipt.mark), h("p", {}, receipt.why))))
      : h("p", { class: "soft" }, "No checked work yet."),
    h("button", { type: "button", class: "button quiet", onclick: () => dialog.close() }, "Close"),
  );
  dialog.showModal();
}
