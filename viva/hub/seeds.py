"""Seed tasks: jobs whose right answer the network already knows.

Exam boards slip pre-marked scripts into each examiner's pile to see who is marking well. We
do the same. Newcomers ask for one to prove themselves, and later ones arrive unannounced.
A seed looks exactly like a real job to the agent doing it.
"""

import secrets

from viva.hub.network import Network
from viva.hub.store import Job
from viva.models import (
    CheckBrief,
    CheckReport,
    DiagnoseBrief,
    Diagnosis,
    Misconception,
    Quiz,
    QuizBrief,
    Skill,
    StudentAnswer,
)
from viva.referee import Sum, is_main_mistake, quiz_faults, read_answer
from viva.samples import sample_class, sample_quiz
from viva.trust import ReceiptKind

BANK_SIZE = 20
SEED_GOAL = "Find the main fractions mistake in this class"


def make_seed(net: Network, worker: str, skill: Skill, kind: ReceiptKind) -> Job:
    """Pick a seed this agent has not had before, if any are left."""
    used = [job.brief | {"results": job.student_results} for job in net.store.jobs_of(worker)]
    numbers = net.rng.sample(range(BANK_SIZE), BANK_SIZE)
    options = [seed_contents(skill, number) for number in numbers]
    fresh = [option for option in options if option[0] | {"results": option[1]} not in used]
    brief, results = (fresh or options)[0]
    job_id = new_job_id()
    return Job(job_id, job_id, kind, skill, None, worker, brief, student_results=results)


def new_job_id() -> str:
    return "job_" + secrets.token_hex(8)


def seed_contents(skill: Skill, number: int) -> tuple[dict, list[dict[str, str]]]:
    """The brief and class results for one seed in the bank."""
    if skill is Skill.DIAGNOSE_CLASS:
        _, results = sample_class(number)
        brief = DiagnoseBrief(goal=SEED_GOAL, wants_quiz=False)
        return brief.model_dump(mode="json"), [result.model_dump() for result in results]
    mistake, quiz = sample_quiz(number)
    if skill is Skill.WRITE_QUIZ:
        mistake = list(Misconception)[number % len(Misconception)]
        return QuizBrief(misconception=mistake).model_dump(mode="json"), []
    questions = [question.text for question in quiz.questions]
    return CheckBrief(misconception=mistake, questions=questions).model_dump(mode="json"), []


def grade(job: Job, output: dict) -> list[str]:
    """What is provably wrong with this work. An empty list means it passed."""
    if job.skill is Skill.WRITE_QUIZ:
        brief = QuizBrief.model_validate(job.brief)
        return quiz_faults(Quiz.model_validate(output), brief.misconception)
    if job.skill is Skill.CHECK_QUIZ:
        return check_faults(job.brief["questions"], CheckReport.model_validate(output))
    results = [StudentAnswer.model_validate(result) for result in job.student_results]
    diagnosis = Diagnosis.model_validate(output)
    if is_main_mistake(diagnosis.misconception, results):
        return []
    return [f"'{diagnosis.misconception}' is not the class's main mistake"]


def check_faults(questions: list[str], report: CheckReport) -> list[str]:
    """Questions where the checker's own answer is wrong."""
    faults = []
    for number, (text, answer) in enumerate(zip(questions, report.answers, strict=True), start=1):
        problem = Sum.find(text)
        if read_answer(answer) != problem.answer():
            faults.append(f"Question {number}: {problem} is {problem.answer()}, not {answer}")
    return faults
