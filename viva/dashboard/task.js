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
  const progress = task && ["offered", "working"].includes(task.status) ? steps(task.job_id, state.agents) : null;
  renderIfChanged(sheet, { task, progress, mode: state.mode, chosen, stopped: state.network_stopped, ready: state.team_ready, exam_problem: state.exam_problem }, () => {
    if (!task) return chooser(state, act);
    if (task.paused && !["passed", "failed", "cancelled"].includes(task.status)) return paused();
    if (progress) return following(progress, act);
    if (task.status === "delivered") return deciding(task, act);
    return finished(task, state, act);
  });
}

const title = (text) => h("h2", { id: "task-title" }, text);
const yourTurn = (text) => h("div", { class: "turn" }, title(text), h("span", { class: "tag" }, "Your turn"));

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
    yourTurn("Which class needs help?"),
    h(
      "div",
      { class: "stack" },
      h("label", { for: "class-choice" }, "Made-up class"),
      h(
        "div",
        { class: "actions" },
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
        h("button", { type: "button", class: "button", disabled: !state.team_ready, onclick: () => start({ class_number: chosen }) }, "Ask for a practice quiz"),
      ),
    ),
    state.team_ready ? null : h("p", { role: "status" }, "The agents are still earning enough trust to be hired. They are sitting their first exams."),
    state.exam_problem ? h("p", { class: "warning" }, `The last exam went wrong, so that agent may try again. The reason: ${state.exam_problem}`) : null,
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

function steps(taskId, agents) {
  const entries = entriesOf(taskId);
  const has = (test) => entries.some(test);
  const failed = entries.filter((entry) => entry.kind === "checked" && entry.mark === "cross").length;
  const done = [
    has((entry) => entry.kind === "searched" && entry.skill === "write_quiz"),
    entries.filter((entry) => entry.kind === "delivered" && entry.skill === "write_quiz").length > failed,
    has((entry) => entry.kind === "checked" && entry.mark === "tick"),
    false,
  ];
  // Worth suggesting only while it would work: the first author is writing and nobody has stopped it.
  const hired = entries.filter((entry) => entry.kind === "hired" && entry.skill === "write_quiz");
  const author = hired.length === 1 && !done[1] && !failed && agents.find((agent) => agent.agent_id === hired[0].worker && !agent.stopped);
  return { done, failed, author: author ? { id: author.agent_id, name: author.name } : null };
}

function following({ done, failed, author }, act) {
  const now = done.indexOf(false);
  const names = ["Find the class's main mistake", "Write a quiz that targets it", "Solve the quiz without seeing the answers", "Your decision"];
  return [
    title("The agents are working"),
    author
      ? h(
          "div",
          { class: "hint" },
          h("p", {}, "Try this now: stop the author mid-job and see who gets hired."),
          h("button", { type: "button", class: "button stop", onclick: () => act(() => post("stop", { agent_id: author.id })) }, `Stop ${author.name}`),
        )
      : null,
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
    h("div", { class: "actions" }, h("button", { type: "button", class: "button quiet", onclick: () => act(() => post("task/cancel")) }, "Cancel this task")),
  ].filter(Boolean);
}

const paused = () => [title("Paused"), h("p", {}, "You stopped the network. Resume it to carry on with this task.")];

// The result

function result(task) {
  return [
    h("div", { class: "stack" }, h("h3", {}, "What the class gets wrong"), h("p", { class: "written" }, task.summary)),
    h(
      "div",
      { class: `stack ${task.status === "passed" ? "printable" : ""}` },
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
    yourTurn("Is this good enough for your class?"),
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
    h(
      "div",
      { class: "actions" },
      h("button", { type: "button", class: "button", onclick: again }, "Help another class"),
      accepted ? h("button", { type: "button", class: "button quiet", onclick: () => print() }, "Print for students") : null,
    ),
  ];
}
