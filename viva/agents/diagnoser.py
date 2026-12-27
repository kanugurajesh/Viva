"""Finds a class's main mistake, then leads the team that fixes it."""

import time
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

from viva.agents.worker import POLL_SECONDS, CannotDo, Worker
from viva.models import DiagnoseBrief, Diagnosis, Misconception, Skill, StudentAnswer
from viva.referee import WRONG_METHODS

PARTNER_TIMEOUT_SECONDS = 240
MAX_HIRES = 6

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
        """Hire an author and a checker, replacing whoever fails, until a quiz passes."""
        plan = self.brain.ask("planner", self.plan_prompt(brief.goal, mistake), Plan)
        reasons = {step.skill: step.why for step in plan.steps}
        missing = {Skill.WRITE_QUIZ, Skill.CHECK_QUIZ} - set(reasons)
        if missing:
            raise CannotDo(f"My plan forgot a step: {', '.join(sorted(missing))}")

        quiz_brief = {"misconception": mistake, "question_count": brief.question_count}
        tried: set[str] = set()
        quiz_job = None
        for _ in range(MAX_HIRES):
            if quiz_job is None:
                hiring = {"skill": Skill.WRITE_QUIZ, "brief": quiz_brief}
                job = self.hire_and_wait(task_id, hiring, reasons[Skill.WRITE_QUIZ], tried)
                quiz_job = job["job_id"] if job["status"] == "delivered" else None
                continue
            hiring = {"skill": Skill.CHECK_QUIZ, "checks": quiz_job}
            self.hire_and_wait(task_id, hiring, reasons[Skill.CHECK_QUIZ], tried)
            status = self.client.act("job_status", {"job_id": quiz_job})["status"]
            if status == "passed":
                return quiz_job
            if status != "delivered":
                self.say("the quiz failed its check, so I am hiring another author")
                quiz_job = None
        raise CannotDo("I could not get a checked quiz after several tries")

    def hire_and_wait(
        self, task_id: str, hiring: dict[str, Any], why: str, tried: set[str]
    ) -> dict[str, Any]:
        """Hire the best available partner for one step and wait for the work."""
        search = {"skill": hiring["skill"], "task_id": task_id}
        candidates = self.client.act("find_partner", search, why)["candidates"]
        available = [c for c in candidates if c["eligible"] and c["agent_id"] not in tried]
        if not available:
            raise CannotDo(f"Nobody trustworthy is available for '{hiring['skill']}'")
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
