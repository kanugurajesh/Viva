"""The life of a job: hire, accept, deliver, check, settle.

A task is a first job plus the jobs hired under it. Nobody earns credit for a pass until the
person who asked for the task accepts the result. Proven failures count straight away.
"""

from typing import Any

from pydantic import BaseModel, Field, ValidationError

from viva.hub import seeds
from viva.hub.discovery import find_partners, owner_of, why_not
from viva.hub.gate import Refused
from viva.hub.network import Network
from viva.hub.store import OPEN, Agent, Job, JobStatus
from viva.models import (
    CheckBrief,
    CheckReport,
    DiagnoseBrief,
    Diagnosis,
    Message,
    Quiz,
    QuizBrief,
    Skill,
    StudentAnswer,
)
from viva.referee import (
    RefereeError,
    Sum,
    class_problem,
    exposes,
    layout_problems,
    read_answer,
)
from viva.trust import Receipt, ReceiptKind


class PartnerSearch(BaseModel):
    skill: Skill
    task_id: str | None = None


class HireRequest(BaseModel):
    worker: str
    skill: Skill
    task_id: str | None = Field(default=None, description="Set when hiring inside a task")
    brief: dict[str, Any] = {}
    student_results: list[StudentAnswer] = Field(default=[], max_length=1000)
    checks: str | None = Field(default=None, description="The quiz job to check")


class JobRequest(BaseModel):
    job_id: str


class ExamRequest(BaseModel):
    skill: Skill


class Delivery(BaseModel):
    job_id: str
    output: dict[str, Any]


class Verdict(BaseModel):
    job_id: str
    accepted: bool


class Nothing(BaseModel):
    pass


# Finding and hiring


def find_partner(net: Network, agent: Agent, message: Message, body: PartnerSearch) -> dict:
    found = find_partners(net, agent, body.skill, body.task_id)
    ranking = [
        {
            "agent_id": candidate.agent_id,
            "name": candidate.name,
            "score": candidate.score,
            "eligible": candidate.eligible,
            "reason": candidate.reason,
        }
        for candidate in found
    ]
    net.store.log(
        "searched",
        agent.agent_id,
        message.why,
        skill=body.skill,
        task_id=body.task_id,
        ranking=ranking,
    )
    return {"candidates": ranking}


def hire(net: Network, agent: Agent, message: Message, body: HireRequest) -> dict:
    worker = net.store.agent(body.worker)
    if worker is None or worker.stopped or worker.revoked:
        raise Refused("unavailable", "That agent does not exist or can no longer work")
    if body.skill not in worker.profile.skills:
        raise Refused("wrong_skill", f"{worker.profile.name} does not offer '{body.skill}'")
    if body.task_id:
        _require_place_in_task(net, agent, body.task_id)
        if body.student_results:
            raise Refused("private_results", "Class results may only go to the lead of a task")
        # RULE: a lead spends somebody else's trust, so it must follow the same rules as discovery.
        if agent.agent_id == net.store.job(body.task_id).worker:
            problem = why_not(net, agent, worker, body.skill, body.task_id)
            if problem:
                raise Refused("not_eligible", f"{worker.profile.name} cannot be hired: {problem}")

    # RULE: only ask what can be answered. Any diagnosis of a class with no mistakes would be
    # "wrong", so a stranger could post one, reject the work, and ruin an honest agent.
    if body.skill is Skill.DIAGNOSE_CLASS and (problem := class_problem(body.student_results)):
        raise Refused("bad_results", problem[:400])

    job_id = seeds.new_job_id()
    brief = _make_brief(net, agent, worker, body)
    job = Job(
        job_id=job_id,
        task_id=body.task_id or job_id,
        kind=ReceiptKind.JOB,
        skill=body.skill,
        requester=agent.agent_id,
        worker=worker.agent_id,
        brief=brief.model_dump(mode="json"),
        student_results=[result.model_dump() for result in body.student_results],
        checks=body.checks if body.skill is Skill.CHECK_QUIZ else None,
    )
    net.store.add_job(job)
    # Kept for the audit. A first job needs none: whoever accepts the work signs for it later.
    # Leaving it out also keeps class results, which only a first job carries, out of the log.
    signed = None if job.is_first else message.model_dump(mode="json")
    _log_job(net, "hired", agent.agent_id, message.why, job, worker=worker.agent_id, message=signed)
    if net.rng.random() < net.surprise_rate:
        _issue_seed(net, worker.agent_id, body.skill, ReceiptKind.SEED)
    return {"job_id": job_id, "task_id": job.task_id}


def _require_place_in_task(net: Network, agent: Agent, task_id: str) -> None:
    first = net.store.job(task_id)
    if first is None or agent.agent_id not in (first.requester, first.worker):
        raise Refused("not_your_task", "Only the people running a task can hire for it")
    if first.status in (JobStatus.PASSED, JobStatus.FAILED, JobStatus.CANCELLED):
        raise Refused("task_closed", "This task is already finished")


def _make_brief(net: Network, agent: Agent, worker: Agent, body: HireRequest) -> BaseModel:
    if body.skill is not Skill.CHECK_QUIZ:
        shape = DiagnoseBrief if body.skill is Skill.DIAGNOSE_CLASS else QuizBrief
        return _read(shape, body.brief, "bad_brief")

    quiz_job = net.store.job(body.checks or "")
    if quiz_job is None or quiz_job.skill is not Skill.WRITE_QUIZ:
        raise Refused("nothing_to_check", "Name the quiz job to check")
    if quiz_job.task_id != body.task_id or quiz_job.status is not JobStatus.DELIVERED:
        raise Refused("nothing_to_check", "That quiz is not waiting for a check in this task")
    # RULE: one check at a time, or a friend's later check could overturn a proven fault.
    if any(job.status in OPEN for job in _checks_of(net, quiz_job)):
        raise Refused("already_being_checked", "Another agent is checking that quiz")
    if len({agent.owner, worker.owner, owner_of(net, quiz_job.worker)}) < 3:
        raise Refused(
            "conflict_of_interest", "Hirer, author and checker need three different owners"
        )
    quiz = Quiz.model_validate(quiz_job.output)
    return CheckBrief(
        misconception=quiz_job.brief["misconception"],
        questions=[question.text for question in quiz.questions],
    )


# Seed tasks


def request_exam(net: Network, agent: Agent, message: Message, body: ExamRequest) -> dict:
    """A newcomer asks to be tested, to earn its first trust."""
    if body.skill not in agent.profile.skills:
        raise Refused("wrong_skill", f"Your profile does not list '{body.skill}'")
    waiting = [
        job
        for job in net.store.jobs_of(agent.agent_id)
        if job.kind is ReceiptKind.EXAM and job.status in OPEN
    ]
    if waiting:
        raise Refused("exam_waiting", "Finish your current exam first")
    job = _issue_seed(net, agent.agent_id, body.skill, ReceiptKind.EXAM, message.why)
    return {"job_id": job.job_id}


def _issue_seed(
    net: Network, worker: str, skill: Skill, kind: ReceiptKind, why: str = "Hidden quality check"
) -> Job:
    job = seeds.make_seed(net, worker, skill, kind)
    net.store.add_job(job)
    _log_job(net, "tested", "network", why, job, worker=worker, test=kind)
    return job


# Doing the work


def inbox(net: Network, agent: Agent, message: Message, body: Nothing) -> dict:
    """Open jobs. Nothing here may reveal a hidden test: not who asked, nor when it arrived."""
    open_jobs = [job for job in net.store.jobs_of(agent.agent_id) if job.status in OPEN]
    open_jobs.sort(key=lambda job: job.job_id)  # IDs are random, so this hides arrival order
    return {
        "jobs": [
            {"job_id": job.job_id, "skill": job.skill, "brief": job.brief, "status": job.status}
            for job in open_jobs
        ]
    }


def accept(net: Network, agent: Agent, message: Message, body: JobRequest) -> dict:
    job = _own_job(net, agent, body.job_id, JobStatus.OFFERED)
    net.store.set_job_status(job.job_id, JobStatus.WORKING)
    _log_job(net, "accepted", agent.agent_id, message.why, job)
    # No task ID here: only a real job belongs to a bigger task, so it would give tests away.
    return {"job_id": job.job_id}


def read_class_results(net: Network, agent: Agent, message: Message, body: JobRequest) -> dict:
    """Needs the owner's permission and a job that is about this class."""
    job = _own_job(net, agent, body.job_id, JobStatus.WORKING)
    _log_job(net, "read_results", agent.agent_id, message.why, job, rows=len(job.student_results))
    return {"student_results": job.student_results}


def deliver(net: Network, agent: Agent, message: Message, body: Delivery) -> dict:
    job = _own_job(net, agent, body.job_id, JobStatus.WORKING)
    _check_layout(net, job, body.output)
    net.store.save_delivery(job.job_id, message.model_dump(mode="json"))
    _log_job(net, "delivered", agent.agent_id, message.why, job, output=body.output)

    job = net.store.job(job.job_id)
    if job.kind is not ReceiptKind.JOB:
        _grade_seed(net, job)
    elif job.skill is Skill.CHECK_QUIZ:
        _settle_check(net, job)
    return {"job_id": job.job_id, "status": "delivered"}


def _own_job(net: Network, agent: Agent, job_id: str, status: JobStatus) -> Job:
    job = net.store.job(job_id)
    if job is None or job.worker != agent.agent_id:
        raise Refused("not_your_job", "You have no such job")
    if job.status is not status:
        raise Refused("wrong_stage", f"This job is {job.status}, not {status}")
    return job


def _check_layout(net: Network, job: Job, output: dict) -> None:
    """Refuse work that cannot be judged. The worker may fix it and deliver again."""
    if job.skill is Skill.WRITE_QUIZ:
        quiz = _read(Quiz, output, "bad_delivery")
        problems = layout_problems(quiz, job.brief["question_count"])
        if problems:
            raise Refused("bad_delivery", "; ".join(problems)[:400])
    elif job.skill is Skill.CHECK_QUIZ:
        report = _read(CheckReport, output, "bad_delivery")
        if len(report.answers) != len(job.brief["questions"]):
            raise Refused("bad_delivery", "Give one answer for every question")
        try:
            for answer in report.answers:
                read_answer(answer)
        except RefereeError as error:
            raise Refused("bad_delivery", str(error)) from error
    else:
        diagnosis = _read(Diagnosis, output, "bad_delivery")
        if job.brief["wants_quiz"]:
            quiz_job = net.store.job(diagnosis.quiz_job or "")
            if (
                quiz_job is None
                or quiz_job.task_id != job.task_id
                or quiz_job.skill is not Skill.WRITE_QUIZ
                or quiz_job.status is not JobStatus.PASSED
            ):
                raise Refused("bad_delivery", "Include a quiz from this task that passed its check")


# Settling


def _grade_seed(net: Network, job: Job) -> None:
    faults = seeds.grade(job, job.output)
    status = JobStatus.FAILED if faults else JobStatus.PASSED
    net.store.set_job_status(job.job_id, status)
    test = "an exam" if job.kind is ReceiptKind.EXAM else "a hidden test"
    why = f"Failed {test}. " + "; ".join(faults) if faults else f"Passed {test}"
    _write_receipt(net, job, passed=not faults, why=why, evidence=[job.delivery])


def _compare(quiz_job: Job, check_job: Job) -> tuple[list[str], list[str], list[str]]:
    """Set the author's answers beside the blind check. The referee rules on differences.

    Returns the author's proven faults, the checker's proven faults, and notes for people.
    """
    quiz = Quiz.model_validate(quiz_job.output)
    report = CheckReport.model_validate(check_job.output)
    mistake = quiz_job.brief["misconception"]
    author_faults, checker_faults, notes = [], [], []
    for number, question in enumerate(quiz.questions, start=1):
        problem = Sum.parse(question.expression)
        authors, checkers = read_answer(question.answer), read_answer(report.answers[number - 1])
        if authors != checkers:
            ruling = f"Question {number}: {problem} is {problem.answer()}"
            if authors != problem.answer():
                author_faults.append(f"{ruling}, the author said {authors}")
            if checkers != problem.answer():
                checker_faults.append(f"{ruling}, the checker said {checkers}")
        if number in report.off_target:
            if exposes(mistake, problem):
                notes.append(f"Question {number} was flagged as off target, but it is fine")
            else:
                author_faults.append(f"Question {number}: {problem} does not test the mistake")
        if number in report.unclear:
            notes.append(f"Question {number} may confuse students. A person should look at it")
    return author_faults, checker_faults, notes


def _settle_check(net: Network, check_job: Job) -> None:
    """Decide whether a quiz passed, once its check is in."""
    quiz_job = net.store.job(check_job.checks)
    evidence = [quiz_job.delivery, check_job.delivery]
    author_faults, checker_faults, notes = _compare(quiz_job, check_job)

    # Two agents who lie together never disagree, so some quizzes are marked again at random.
    agreed = not author_faults and not checker_faults
    second_look = agreed and net.rng.random() < net.second_look_rate
    if second_look:
        author_faults = seeds.grade(quiz_job, quiz_job.output)
        checker_faults = seeds.grade(check_job, check_job.output)

    for job, faults in ((quiz_job, author_faults), (check_job, checker_faults)):
        net.store.set_job_status(job.job_id, JobStatus.FAILED if faults else JobStatus.PASSED)
        if faults:
            why = "The referee confirmed faults. " + "; ".join(faults)
            _write_receipt(net, job, passed=False, why=why, evidence=evidence)
    if author_faults or checker_faults:
        found_by = "A random second look found faults" if second_look else "The referee settled it"
        outcome = f"{found_by}. " + "; ".join(author_faults + checker_faults)
    else:
        outcome = "The author and the blind checker agree on every answer"
        if second_look:
            outcome += ". A random second look found nothing wrong either"
    _log_job(
        net,
        "checked",
        check_job.worker,
        outcome,
        quiz_job,
        passed=not author_faults,
        faults=author_faults + checker_faults,
        notes=notes,
    )


def accept_work(net: Network, agent: Agent, message: Message, body: Verdict) -> dict:
    """The person who asked for the task accepts it, or disputes it."""
    job = net.store.job(body.job_id)
    if job is None or not job.is_first or job.requester != agent.agent_id:
        raise Refused("not_your_task", "Only the person who asked for the task can do this")
    ready = JobStatus.PASSED if job.skill is Skill.WRITE_QUIZ else JobStatus.DELIVERED
    if job.status is not ready or any(r.receipt_id == job.job_id for r in net.store.receipts()):
        raise Refused("wrong_stage", "This task is not waiting for a decision")

    acceptance = message.model_dump(mode="json")
    if body.accepted:
        _log_job(net, "completed", agent.agent_id, message.why, job)
        net.store.set_job_status(job.job_id, JobStatus.PASSED)
        # The lead is credited first, because its new standing backs the agents it hired.
        for member in net.store.jobs_in_task(job.task_id):
            if member.status is JobStatus.PASSED:
                evidence = [member.delivery, acceptance]
                _write_receipt(
                    net,
                    member,
                    passed=True,
                    why="Did real work that was accepted",
                    evidence=evidence,
                )
        return {"status": "accepted"}

    # The referee marks everyone's work again, in case an author and a checker lied together.
    team = net.store.jobs_in_task(job.task_id)
    finished = [m for m in team if m.status in (JobStatus.PASSED, JobStatus.DELIVERED)]
    faults = {member.job_id: seeds.grade(member, member.output) for member in finished}
    found = [fault for member_faults in faults.values() for fault in member_faults]
    _log_job(net, "disputed", agent.agent_id, message.why, job, faults=found)
    for member in finished:
        proven = faults[member.job_id]
        status = JobStatus.FAILED if proven else JobStatus.CANCELLED
        net.store.set_job_status(member.job_id, status)
        if proven:
            why = "The referee confirmed faults. " + "; ".join(proven)
            evidence = [member.delivery, acceptance]
            _write_receipt(net, member, passed=False, why=why, evidence=evidence)
    return {"status": "failed" if found else "rejected without proof, so no trust was lost"}


def _write_receipt(net: Network, job: Job, *, passed: bool, why: str, evidence: list) -> None:
    requester = net.store.agent(job.requester) if job.requester else None
    checker = None
    if passed and job.kind is ReceiptKind.JOB and job.skill is Skill.WRITE_QUIZ:
        checker_job = _checks_of(net, job)[-1]
        # If the checker was wrong, the referee is the one who confirmed the quiz.
        checker = checker_job.worker if checker_job.status is JobStatus.PASSED else None
        evidence = [*evidence, checker_job.delivery]
    receipt = Receipt(
        receipt_id=job.job_id,
        kind=job.kind,
        worker=job.worker,
        worker_owner=owner_of(net, job.worker),
        passed=passed,
        skill=job.skill,
        requester=job.requester,
        requester_owner=requester.owner if requester else None,
        requester_is_teacher=bool(requester and requester.is_teacher),
        checker=checker,
    )
    net.store.add_receipt(receipt, why, evidence, task_id=job.task_id, brief=job.brief)


def _checks_of(net: Network, quiz_job: Job) -> list[Job]:
    """Every job that was hired to check this quiz, oldest first."""
    team = net.store.jobs_in_task(quiz_job.task_id)
    return [job for job in team if job.checks == quiz_job.job_id]


# Following and cancelling


def job_status(net: Network, agent: Agent, message: Message, body: JobRequest) -> dict:
    """For whoever asked for the job, and whoever asked for the task it belongs to."""
    job = net.store.job(body.job_id)
    first = net.store.job(job.task_id) if job else None
    if job is None or agent.agent_id not in (job.requester, first.requester):
        raise Refused("not_your_job", "You did not ask for this job")
    return {
        "job_id": job.job_id,
        "status": job.status,
        "output": job.output,
        "unclear": _unclear_questions(net, job),
    }


def _unclear_questions(net: Network, job: Job) -> list[int]:
    """Questions a checker found confusing. An opinion for people to judge, so no trust is lost."""
    checks = _checks_of(net, job)
    return sorted({number for check in checks for number in check.output.get("unclear", [])})


def cancel(net: Network, agent: Agent, message: Message, body: JobRequest) -> dict:
    """Give up on a job, for example when the worker never answers. Costs nobody any trust."""
    job = net.store.job(body.job_id)
    if job is None or job.requester != agent.agent_id:
        raise Refused("not_your_job", "You did not ask for this job")
    cancel_job(net, job, agent.agent_id, message.why)
    return {"status": "cancelled"}


def give_up(net: Network, agent: Agent, message: Message, body: JobRequest) -> dict:
    """A worker admits it cannot do a job. Honesty is free, unlike handing in bad work."""
    job = net.store.job(body.job_id)
    if job is None or job.worker != agent.agent_id or job.status not in OPEN:
        raise Refused("not_your_job", "You have no such open job")
    cancel_job(net, job, agent.agent_id, message.why)
    return {"status": "cancelled"}


def cancel_job(net: Network, job: Job, actor: str, why: str) -> None:
    """Cancelling a first job cancels everything hired under it. A quiz takes its check with it."""
    everyone = net.store.jobs_in_task(job.task_id)
    affected = everyone if job.is_first else [job, *_checks_of(net, job)]
    for member in affected:
        if member.status in (*OPEN, JobStatus.DELIVERED):
            net.store.set_job_status(member.job_id, JobStatus.CANCELLED)
            _log_job(net, "cancelled", actor, why, member)


def cancel_jobs_of(net: Network, agent_id: str, why: str) -> None:
    """When a person stops an agent, free its work for someone else."""
    for job in net.store.jobs_of(agent_id):
        if job.status in OPEN:
            cancel_job(net, job, "operator", why)


def _log_job(net: Network, kind: str, actor: str, why: str, job: Job, **data: Any) -> None:
    net.store.log(kind, actor, why, job_id=job.job_id, task_id=job.task_id, skill=job.skill, **data)


def _read[T: BaseModel](shape: type[T], data: dict, code: str) -> T:
    try:
        return shape.model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        place = ".".join(map(str, first["loc"]))
        raise Refused(code, f"{place}: {first['msg']}"[:400]) from error
