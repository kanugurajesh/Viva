"""Solves a quiz without seeing the author's answers."""

from typing import Any

from viva.agents.worker import CannotDo, Worker
from viva.models import CheckBrief, CheckReport, Skill
from viva.referee import WRONG_METHODS, RefereeError, read_answer

PROMPT = """You check fraction quizzes before they reach students.

Solve every question below yourself, carefully, step by step. Nobody has told you the
expected answers. Give each answer as a fraction in lowest terms, such as "5/6", or a whole
number, such as "2". Give exactly {count} answers, in order.

The quiz should expose this mistake: {mistake}.
In off_target, list the numbers of any questions where a student making that mistake would
still get the right answer. Leave it empty if there are none.

In unclear, list the numbers of any questions whose story makes no sense, or does not match
the calculation, so a student could be confused. Plain calculations are fine. Leave it empty
if there are none.

Questions:
{questions}
"""


class Checker(Worker):
    skill = Skill.CHECK_QUIZ

    def work(self, job: dict[str, Any]) -> tuple[CheckReport, str]:
        brief = CheckBrief.model_validate(job["brief"])
        report = self.brain.ask("checker", self.prompt(brief), CheckReport)
        if len(report.answers) != len(brief.questions):
            raise CannotDo("I could not match my answers to the questions")
        try:
            for answer in report.answers:
                read_answer(answer)
        except RefereeError as error:
            raise CannotDo(f"I produced an unreadable answer: {error}") from error
        flagged = f" and flagged {report.off_target} as off target" if report.off_target else ""
        if report.unclear:
            flagged += f". Questions {report.unclear} may confuse students"
        return report, f"I solved all {len(report.answers)} questions myself{flagged}"

    @staticmethod
    def prompt(brief: CheckBrief) -> str:
        questions = "\n".join(f"{n}. {text}" for n, text in enumerate(brief.questions, start=1))
        return PROMPT.format(
            count=len(brief.questions),
            mistake=WRONG_METHODS[brief.misconception].description,
            questions=questions,
        )
