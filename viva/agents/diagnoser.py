"""Finds a class's main mistake, then leads the team that fixes it."""

import time
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

from viva.agents.worker import POLL_SECONDS, CannotDo, Worker
from viva.models import DiagnoseBrief, Diagnosis, Misconception, Skill, StudentAnswer
from viva.referee import WRONG_METHODS
from viva.timeline import WORK

PARTNER_TIMEOUT_SECONDS = 240
MAX_HIRES = 6
MAX_PLANS = 3

DIAGNOSE_PROMPT = """You are a maths teacher looking for the ONE main mistake behind a class's
wrong answers. These are the possible mistakes:

{mistakes}

Below is every calculation the class was given, with the answers students wrote and how many
wrote each one. For each possible mistake, work out what a student making it would write, and
see which mistake explains the most wrong answers. Ignore one-off slips.

{table}

In the summary, tell the teacher in two or three plain sentences what students are doing wrong
and quote one real example from the table.
"""

PLAN_PROMPT = """You lead a small team that helps a teacher. The teacher asked:

"{goal}"

You found that the class makes this mistake: {mistake}.

You cannot write or check questions yourself, but you can hire agents with these skills:
- write_quiz: writes practice questions that target a mistake
- check_quiz: solves a finished quiz without seeing the answers, to catch errors

List the help you need, in the order you need it. For each, give one short reason a teacher
would understand. A quiz must never reach students unchecked.
"""


class Findings(BaseModel):
    misconception: Misconception
    summary: str = Field(max_length=600)


class Step(BaseModel):
    skill: Skill
    why: str = Field(max_length=300)


class Plan(BaseModel):
    steps: list[Step] = Field(min_length=1, max_length=4)


def plan_problem(skills: list[Skill]) -> str | None:
    """Why the network would not allow this plan, or None if it would."""
    if Skill.DIAGNOSE_CLASS in skills:
        return "You have already found the mistake, so do not hire anyone to find it."
    if skills.count(Skill.WRITE_QUIZ) != 1:
        return "The teacher needs one quiz, so plan write_quiz exactly once."
    if skills[0] is Skill.CHECK_QUIZ:
        return "There is no quiz to check until somebody has written one."
    if Skill.CHECK_QUIZ not in skills:
        return "The quiz would reach students without a check."
    if skills.count(Skill.CHECK_QUIZ) > 1:
        return "A quiz is settled by its first check, so plan check_quiz once."
    return None


class Diagnoser(Worker):
    skill = Skill.DIAGNOSE_CLASS

    def work(self, job: dict[str, Any]) -> tuple[Diagnosis, str]:
        brief = DiagnoseBrief.model_validate(job["brief"])
        why = "I need the answers to see what students get wrong"
        rows = self.client.act("read_class_results", {"job_id": job["job_id"]}, why)
        results = [StudentAnswer.model_validate(row) for row in rows["student_results"]]

        found = self.brain.ask("diagnoser", self.diagnose_prompt(results), Findings)
        diagnosis = Diagnosis(misconception=found.misconception, summary=found.summary)
        if brief.wants_quiz:
            diagnosis.quiz_job = self.lead_team(job["job_id"], brief, found.misconception)
        return diagnosis, found.summary

    # Leading the team

    def lead_team(self, task_id: str, brief: DiagnoseBrief, mistake: Misconception) -> str:
        """Work through the plan, replacing whoever fails, until a quiz has passed its check."""
        steps = self.make_plan(brief.goal, mistake)
        quiz_brief = {"misconception": mistake, "question_count": brief.question_count}
        tried: set[str] = set()
        position = 0
        quiz_job = None
        for _ in range(MAX_HIRES):
            step = steps[position]
            if step.skill is Skill.WRITE_QUIZ:
                hiring = {"skill": step.skill, "brief": quiz_brief}
                job = self.hire_and_wait(task_id, hiring, step.why, tried)
                if job["status"] == "delivered":
                    quiz_job = job["job_id"]
                    position += 1
                continue
            self.hire_and_wait(task_id, {"skill": step.skill, "checks": quiz_job}, step.why, tried)
            status = self.client.act("job_status", {"job_id": quiz_job})["status"]
            if status == "passed":
                return quiz_job
            if status != "delivered":
                self.say("the quiz failed its check, so I am hiring another author")
                position -= 1
        raise CannotDo("I could not get a checked quiz after several tries")

    def make_plan(self, goal: str, mistake: Misconception) -> list[Step]:
        """The model plans the work. A plan that cannot work goes back to it with the reason."""
        prompt = self.plan_prompt(goal, mistake)
        for _ in range(MAX_PLANS):
            steps = self.brain.ask("planner", prompt, Plan).steps
            problem = plan_problem([step.skill for step in steps])
            if problem is None:
                return steps
            self.say(f"my plan will not work: {problem}")
            prompt = f"{self.plan_prompt(goal, mistake)}\nYour last plan cannot work: {problem}"
        raise CannotDo(f"I could not make a plan that works. {problem}")

    def hire_and_wait(
        self, task_id: str, hiring: dict[str, Any], why: str, tried: set[str]
    ) -> dict[str, Any]:
        """Hire the best available partner for one step and wait for the work."""
        search = {"skill": hiring["skill"], "task_id": task_id}
        candidates = self.client.act("find_partner", search, why)["candidates"]
        available = [c for c in candidates if c["eligible"] and c["agent_id"] not in tried]
        if not available:
            work = WORK[hiring["skill"]]
            raise CannotDo(f"No other agent with enough trust is free to {work}")
        best = available[0]
        reason = f"{best['name']} is the best choice: {best['reason']}. {why}"
        body = {"worker": best["agent_id"], "task_id": task_id} | hiring
        job_id = self.client.act("hire", body, reason[:500])["job_id"]

        deadline = time.monotonic() + PARTNER_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            job = self.client.act("job_status", {"job_id": job_id})
            if job["status"] == "cancelled":
                tried.add(best["agent_id"])
            if job["status"] not in ("offered", "working"):
                return job
            time.sleep(POLL_SECONDS)
        self.client.act("cancel", {"job_id": job_id}, f"{best['name']} took too long")
        tried.add(best["agent_id"])
        return {"job_id": job_id, "status": "cancelled"}

    # Prompts

    @staticmethod
    def diagnose_prompt(results: list[StudentAnswer]) -> str:
        """Totals only. Student names, even made-up ones, are not sent to the model."""
        answers: dict[str, Counter[str]] = {}
        for result in results:
            answers.setdefault(result.expression, Counter())[result.answer] += 1
        table = "\n".join(
            f"{expression}: "
            + ", ".join(f"{answer} (x{count})" for answer, count in counts.most_common())
            for expression, counts in answers.items()
        )
        mistakes = "\n".join(f"- {m}: {method.description}" for m, method in WRONG_METHODS.items())
        return DIAGNOSE_PROMPT.format(mistakes=mistakes, table=table)

    @staticmethod
    def plan_prompt(goal: str, mistake: Misconception) -> str:
        return PLAN_PROMPT.format(goal=goal, mistake=WRONG_METHODS[mistake].description)
