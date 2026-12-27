// The teacher's worksheet: choose a class, follow the work, then accept or reject it.

import { get, post } from "./api.js";
import { h, mark, renderIfChanged } from "./dom.js";
import { entriesOf } from "./timeline.js";

const sheet = document.getElementById("task");
let classes = [];
let chosen = 0;
let startingOver = false;

export async function loadClasses() {
  classes = await get("classes");
}

export function showTask(state, act) {
  const task = startingOver ? null : state.task;
  const progress = task && ["offered", "working"].includes(task.status) ? steps(task.job_id) : null;
  renderIfChanged(sheet, { task, progress, mode: state.mode, chosen, stopped: state.network_stopped, ready: state.team_ready }, () => {
    if (!task) return chooser(state, act);
    if (task.paused && !["passed", "failed", "cancelled"].includes(task.status)) return paused();
    if (progress) return following(progress);
    if (task.status === "delivered") return deciding(task, act);
    return finished(task, state, act);
  });
}

const title = (text) => h("h2", { id: "task-title" }, text);

// Choosing a class

function chooser(state, act) {
  const current = classes[chosen];
  if (!current) return title("Loading classes");
  const start = (body) =>
    act(async () => {
      await post("task", body);
      startingOver = false;
    });
  return [
    title("Which class needs help?"),
    h(
      "div",
      { class: "stack" },
      h("label", { for: "class-choice" }, "Made-up class"),
      h(
        "select",
        {
          id: "class-choice",
          onchange: (event) => {
            chosen = Number(event.target.value);
            showTask(state, act);
            document.getElementById("class-choice").focus();
          },
        },
        classes.map((entry) => h("option", { value: entry.number, selected: entry.number === chosen }, entry.title)),
      ),
    ),
    h(
      "table",
      {},
      h("thead", {}, h("tr", {}, h("th", {}, "Question"), h("th", {}, `What ${current.students} students answered`))),
      h(
        "tbody",
        {},
        current.sums.map((sum) =>
          h(
            "tr",
            {},
            h("td", { class: "nowrap" }, sum.expression),
            h("td", {}, sum.answers.map(([answer, count]) => `${answer} (${count} ${count === 1 ? "student" : "students"})`).join(", ")),
          ),
        ),
      ),
    ),
    h(
      "div",
      { class: "actions" },
      h("button", { type: "button", class: "button", disabled: !state.team_ready, onclick: () => start({ class_number: chosen }) }, "Ask for a practice quiz"),
    ),
    state.team_ready ? null : h("p", { role: "status" }, "The agents are still earning enough trust to be hired. They start by sitting two exams each."),
    state.mode === "live" ? upload(start) : h("p", { class: "soft" }, "To use your own class, run Viva with a Gemini key."),
  ].filter(Boolean);
}

function upload(start) {
  const read = async (event) => {
    const [file] = event.target.files;
    if (file) await start({ csv: await file.text() });
    event.target.value = "";
  };
  return h(
    "div",
    { class: "stack" },
    h("label", { for: "own-class" }, "Or use your own made-up results"),
    h("input", { id: "own-class", type: "file", accept: ".csv,text/csv", onchange: read }),
    h("p", { class: "soft" }, "A CSV file with the columns student, expression, answer. Write sums like 1/2 ÷ 3/4."),
  );
}

// Following the work

function steps(taskId) {
  const entries = entriesOf(taskId);
  const has = (test) => entries.some(test);
  const failed = entries.filter((entry) => entry.kind === "checked" && entry.mark === "cross").length;
  const done = [
    has((entry) => entry.kind === "searched" && entry.skill === "write_quiz"),
    entries.filter((entry) => entry.kind === "delivered" && entry.skill === "write_quiz").length > failed,
    has((entry) => entry.kind === "checked" && entry.mark === "tick"),
    false,
  ];
  return { done, failed };
}

function following({ done, failed }) {
  const now = done.indexOf(false);
  const names = ["Find the class's main mistake", "Write a quiz that targets it", "Solve the quiz without seeing the answers", "Your decision"];
  return [
    title("The agents are working"),
    h(
      "ol",
      { class: "steps" },
      names.map((name, index) =>
        h(
          "li",
          { class: done[index] ? "done" : index === now ? "now" : "", "aria-current": index === now ? "step" : null },
          done[index] ? mark("tick", "Done") : h("span", { class: "count" }, `${index + 1}.`),
          name,
        ),
      ),
    ),
    failed ? h("p", {}, "A quiz failed its check, so the lead is hiring another author.") : null,
    h("p", { class: "soft" }, "Nobody chose these agents. The lead hires them by proven skill and trust."),
  ].filter(Boolean);
}

const paused = () => [title("Paused"), h("p", {}, "You stopped the network. Resume it to carry on with this task.")];

// The result

function result(task) {
  return [
    h("div", { class: "stack" }, h("h3", {}, "What the class gets wrong"), h("p", { class: "written" }, task.summary)),
    h(
      "div",
      { class: "stack" },
      h("h3", {}, task.quiz.title),
      h(
        "ol",
        { class: "questions" },
        task.quiz.questions.map((question, index) =>
          h(
            "li",
            {},
            h("span", {}, question.text),
            h("span", { class: "answer" }, question.answer),
            task.unclear.includes(index + 1)
              ? h("p", { class: "warning" }, "The Checker thinks this could confuse students.")
              : null,
          ),
        ),
      ),
    ),
  ];
}

function deciding(task, act) {
  const decide = (accepted) => act(() => post("task/decision", { accepted }));
  return [
    title("Is this good enough for your class?"),
    ...result(task),
    h("p", {}, "The agents earn nothing until you accept. If you reject it, the referee marks everyone's work again, and only proven faults cost trust."),
    h(
      "div",
      { class: "actions" },
      h("button", { type: "button", class: "button go", onclick: () => decide(true) }, "Accept the quiz"),
      h("button", { type: "button", class: "button stop", onclick: () => decide(false) }, "Reject the quiz"),
    ),
  ];
}

function finished(task, state, act) {
  const again = () => {
    startingOver = true;
    showTask(state, act);
  };
  const accepted = task.status === "passed";
  return [
    title(accepted ? "You accepted this quiz" : "This task ended without a quiz"),
    accepted
      ? h("p", {}, "The agents who made it have gained trust.")
      : h("p", {}, task.ended_because ?? "The agents could not finish it."),
    ...(accepted ? result(task) : []),
    h("div", { class: "actions" }, h("button", { type: "button", class: "button", onclick: again }, "Help another class")),
  ];
}
