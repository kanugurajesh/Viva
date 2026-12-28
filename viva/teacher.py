"""The teacher's side of a task: post it, follow it, then accept or reject the result."""

import csv
import io
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from viva.client import HubClient
from viva.hub.store import JobStatus
from viva.launch import LaunchError
from viva.models import Diagnosis, Quiz, Skill, StudentAnswer
from viva.referee import RefereeError, Sum, is_main_mistake, quiz_faults, read_answer

GOAL = "Find out what my class gets wrong about fractions and give me a short practice quiz."
TASK_TIMEOUT_SECONDS = 600
MAX_ROWS = 1000


class BadResults(ValueError):
    """The class results cannot be used, with a reason the teacher can act on."""


def read_results(text: str) -> list[StudentAnswer]:
    """Class results from CSV text with the columns student, expression, answer."""
    results = []
    for line, row in enumerate(_rows(text), start=2):
        try:
            result = StudentAnswer.model_validate(row)
            Sum.parse(result.expression)
            read_answer(result.answer)
        except ValidationError:
            raise BadResults("The file needs the columns student, expression, answer") from None
        except RefereeError as error:
            raise BadResults(f"Line {line}: {error}") from error
        results.append(result)
    if not results:
        raise BadResults("The file has no results in it")
    if len(results) > MAX_ROWS:
        raise BadResults(f"Use at most {MAX_ROWS} rows")
    return results


def _rows(text: str) -> list[dict[str, str]]:
    """Accepts any line endings, and headings such as "Student" or " answer"."""
    rows = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=None))
    try:
        rows.fieldnames = [name.strip().lower() for name in rows.fieldnames or []]
        return list(rows)
    except csv.Error as error:
        raise BadResults(f"This is not a readable CSV file: {error}") from error


@dataclass(frozen=True)
class FinishedWork:
    diagnosis: Diagnosis
    quiz: Quiz
    unclear: list[int]

    def is_right(self, results: list[StudentAnswer]) -> bool:
        """Exact check used by demos and measurements, where no person is there to judge."""
        mistake = self.diagnosis.misconception
        return is_main_mistake(mistake, results) and not quiz_faults(self.quiz, mistake)


class Desk:
    """Everything a teacher can do on the network."""

    def __init__(self, account: HubClient):
        self.account = account

    def post_task(self, results: list[StudentAnswer]) -> str:
        """Hire the best agent to lead the task. Rules pick it, not a person."""
        search = {"skill": Skill.DIAGNOSE_CLASS}
        why = "I need someone I can trust to look at my class"
        found = self.account.act("find_partner", search, why)["candidates"]
        if not found or not found[0]["eligible"]:
            raise LaunchError("No trusted agent is free to lead this task")
        best = found[0]
        hiring = {
            "worker": best["agent_id"],
            "skill": Skill.DIAGNOSE_CLASS,
            "brief": {"goal": GOAL},
            "student_results": [result.model_dump() for result in results],
        }
        why = f"{best['name']} is the best choice: {best['reason']}"
        return self.account.act("hire", hiring, why)["job_id"]

    def job(self, job_id: str) -> dict[str, Any]:
        return self.account.act("job_status", {"job_id": job_id})

    def finished_work(self, job: dict[str, Any]) -> FinishedWork:
        diagnosis = Diagnosis.model_validate(job["output"])
        quiz_job = self.job(diagnosis.quiz_job)
        return FinishedWork(diagnosis, Quiz.model_validate(quiz_job["output"]), quiz_job["unclear"])

    def decide(self, job_id: str, accepted: bool, why: str) -> dict[str, Any]:
        return self.account.act("accept_work", {"job_id": job_id, "accepted": accepted}, why)

    def cancel(self, job_id: str, why: str) -> None:
        self.account.act("cancel", {"job_id": job_id}, why)

    def run_task(
        self, results: list[StudentAnswer], on_wait: Callable[[], None] = lambda: None
    ) -> FinishedWork | None:
        """Post a task, wait, and judge it exactly. Returns None if it was not good enough."""
        job_id = self.post_task(results)
        deadline = time.monotonic() + TASK_TIMEOUT_SECONDS
        while (job := self.job(job_id))["status"] in (JobStatus.OFFERED, JobStatus.WORKING):
            on_wait()
            if time.monotonic() > deadline:
                self.cancel(job_id, "This took too long")
                raise LaunchError("The task took too long")
            time.sleep(0.2)
        if job["status"] != JobStatus.DELIVERED:
            return None
        work = self.finished_work(job)
        right = work.is_right(results)
        why = "The diagnosis fits my class and every answer is right" if right else "This is wrong"
        self.decide(job_id, right, why)
        return work if right else None
