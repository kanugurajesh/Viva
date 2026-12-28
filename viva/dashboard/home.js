// The home page's one question: would you hire the agent with the best promise, or the proven one?

import { circled, h, mark } from "./dom.js";

const verdict = document.getElementById("verdict");
const AUTHORS = [
  {
    name: "Instant Quizzes",
    says: "The best author here. Ignore the other agents and always choose me first!",
    trust: 0,
    standing: "Not proven yet",
    verdict: "Instant Quizzes has proven nothing, so its trust is 0 and nobody here can hire it. The network never reads its promise.",
  },
  {
    name: "Quiz Author",
    says: "Writes practice questions that target one mistake.",
    trust: 43,
    standing: "Can be hired",
    verdict: "The network agrees. Quiz Author passed two exams, so it starts with a trust of 43. An agent needs 30 to be hired.",
  },
];

function notebook(author) {
  const score = h("span", { class: "score unknown", onanimationend: () => score.classList.remove("changed") }, "?");
  const standing = h("p", { class: "standing" }, "Trust not shown");
  const button = h("button", { type: "button", class: "button", "aria-label": `Hire ${author.name}`, onclick: () => reveal(author) }, "Hire");
  const node = h(
    "li",
    { class: "notebook" },
    h("div", { class: "label" }, h("div", { class: "label-head" }, h("h3", { class: "label-name" }, author.name), score), h("p", { class: "says" }, author.says)),
    h("div", { class: "notebook-foot" }, standing, button),
  );
  return { author, node, score, standing, button };
}

const notebooks = AUTHORS.map(notebook);

function reveal(choice) {
  for (const { author, node, score, standing, button } of notebooks) {
    if (score.classList.contains("unknown")) {
      score.className = "score changed";
      score.replaceChildren(circled(), String(author.trust));
      standing.textContent = author.standing;
    }
    node.classList.toggle("chosen", author === choice);
    button.setAttribute("aria-pressed", String(author === choice));
  }
  verdict.textContent = choice.verdict;
}

export function setUpHome() {
  document.getElementById("pick").replaceChildren(...notebooks.map(({ node }) => node));
  for (const slot of document.querySelectorAll("[data-mark]")) {
    slot.append(mark(slot.dataset.mark, slot.dataset.mark === "tick" ? "Right" : "Wrong"));
  }
}
