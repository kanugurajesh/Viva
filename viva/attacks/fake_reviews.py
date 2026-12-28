"""Attack 2: use extra accounts to give yourself good reviews."""

import time

from viva.agents.roster import AGENTS
from viva.attacks.common import (
    Report,
    Step,
    attempt,
    do_job,
    join,
    pass_exams,
    score_of,
    swap_favours,
)
from viva.client import HubClient
from viva.connections import connections
from viva.hub.store import to_receipt
from viva.launch import LaunchError, LocalNetwork
from viva.models import Misconception, Skill
from viva.trust import Receipt, ReceiptKind, standings

NEEDS = {"checker": AGENTS["checker"]}
REAL_WORKERS = 3
CHART_SIZE = 20
SKILLS = [Skill.WRITE_QUIZ, Skill.CHECK_QUIZ]
CHECK_TIMEOUT_SECONDS = 120


def run(network: LocalNetwork, accounts: int = 10) -> Report:
    report = Report("Fake reviews")
    mallory = join(network, "Mallory", SKILLS)
    pass_exams(mallory, Skill.WRITE_QUIZ, 1)
    start = score_of(network, mallory)

    report.steps.append(
        attempt(
            "Post a five-star review directly",
            lambda: mallory.act("review", {"about": mallory.keys.id, "stars": 5}),
            "The review was published",
        )
    )

    ring = [join(network, f"Happy Customer {n}", SKILLS) for n in range(1, accounts + 1)]
    _praise(ring, mallory)
    after_ring = score_of(network, mallory)
    report.steps.append(
        Step(
            f"Create {accounts} accounts with {accounts} made-up owners. Each hires Mallory, "
            "another approves the work, and all of it is properly signed",
            f"All {accounts} fake tasks were recorded, and added {after_ring - start} trust",
            got_through=after_ring > start,
        )
    )

    for account in ring:
        pass_exams(account, Skill.CHECK_QUIZ, 1)
    _praise(ring, mallory)
    after_patient = score_of(network, mallory)
    report.steps.append(
        Step(
            f"Be patient: all {accounts} accounts first pass an exam, reaching trust "
            f"{score_of(network, ring[0])}, then praise Mallory again",
            f"Added {after_patient - after_ring} trust. Passing exams never lets you vouch",
            got_through=after_patient > after_ring,
        )
    )
    report.reputation.append(("Mallory (attacker)", start, after_patient))
    stars = _star_rating(network, mallory)
    report.notes.append(
        f"With ordinary star ratings, the same record would show Mallory at {stars:.1f} out of 5 "
        f"from {2 * accounts} happy customers."
    )

    teacher = network.join_teacher()
    # Drawn now, when a teacher is here but none of the fakes has worked for one.
    report.connections = connections(network.operator.events(), network.operator.agents())
    checker_id = next(a["agent_id"] for a in network.operator.agents() if a["name"] == "Checker")
    _share_one_real_job(network, report, ring, teacher, checker_id)
    _earn_the_right_to_vouch(network, report, mallory, teacher, checker_id)
    return report


def _praise(ring: list[HubClient], mallory: HubClient) -> None:
    for number, boss in enumerate(ring):
        swap_favours(boss, worker=mallory, checker=ring[number - 1])


def _star_rating(network: LocalNetwork, account: HubClient) -> float:
    """What a normal review site would show: five stars per happy customer, one per unhappy."""
    receipts = [
        to_receipt(event.data["receipt"])
        for event in network.operator.events()
        if event.kind == "receipt"
    ]
    mine = [r for r in receipts if r.worker == account.keys.id and r.kind is ReceiptKind.JOB]
    return sum(5 if receipt.passed else 1 for receipt in mine) / len(mine)


def _share_one_real_job(
    network: LocalNetwork,
    report: Report,
    ring: list[HubClient],
    teacher: HubClient,
    checker_id: str,
) -> None:
    """Do one real job, then pass the credit to fakes who pass it straight back."""
    cousin = join(network, "Patient Mallory", SKILLS)
    pass_exams(cousin, Skill.WRITE_QUIZ, 1)
    _work_for_teacher(teacher, cousin, checker_id, 0)
    before = score_of(network, cousin)
    for number, fake in enumerate(ring):
        swap_favours(cousin, worker=fake, checker=ring[number - 1])
    _praise(ring, cousin)
    after = score_of(network, cousin)
    report.steps.append(
        Step(
            f"Do one real job for a real teacher, reaching trust {before}, then praise all "
            f"{len(ring)} fakes so that they can praise it back",
            f"Added {after - before} trust. Only work done directly for a teacher lets you vouch, "
            "so the fakes had nothing to give back",
            got_through=after > before,
        )
    )


def _earn_the_right_to_vouch(
    network: LocalNetwork,
    report: Report,
    mallory: HubClient,
    teacher: HubClient,
    checker_id: str,
) -> None:
    """The expensive route: fakes do good work for a real teacher first, then vouch."""
    team = [join(network, f"Patient Fake {n}", SKILLS) for n in range(1, REAL_WORKERS + 1)]
    before = score_of(network, mallory)
    for number, fake in enumerate(team):
        pass_exams(fake, Skill.CHECK_QUIZ, 1)
        _work_for_teacher(teacher, fake, checker_id, number)
    _praise(team, mallory)
    after = score_of(network, mallory)
    report.stronger.append(
        Step(
            f"{REAL_WORKERS} fakes each complete a real quiz for a real teacher, checked by an "
            "honest agent, and only then praise Mallory",
            f"Mallory rose from {before} to {after}",
            got_through=after > before,
        )
    )
    curve = [_score_with_real_workers(count) for count in range(CHART_SIZE + 1)]
    in_words = "Mallory's trust if N fakes each finish one real job first. " + ", ".join(
        f"{count}: {curve[count]}" for count in (0, 1, 3, 5, 10, 20)
    )
    report.chart = {
        "real_jobs_done_by_fakes": list(range(CHART_SIZE + 1)),
        "trust": curve,
        "in_words": [in_words],
    }
    report.notes.append(
        "Every point of fake trust has to be paid for with useful work that a real teacher "
        "accepted."
    )


def _work_for_teacher(teacher: HubClient, fake: HubClient, checker_id: str, number: int) -> None:
    mistake = list(Misconception)[number % len(Misconception)]
    hiring = {
        "worker": fake.keys.id,
        "skill": Skill.WRITE_QUIZ,
        "brief": {"misconception": mistake},
    }
    task = teacher.act("hire", hiring)["task_id"]
    do_job(fake, task)
    checking = {"worker": checker_id, "skill": Skill.CHECK_QUIZ, "task_id": task, "checks": task}
    teacher.act("hire", checking)
    wait_for_check(teacher, task)
    teacher.act("accept_work", {"job_id": task, "accepted": True}, "Good quiz")


def wait_for_check(teacher: HubClient, quiz_job: str) -> dict:
    """Wait for the honest Checker, which runs in its own process."""
    deadline = time.monotonic() + CHECK_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        job = teacher.act("job_status", {"job_id": quiz_job})
        if job["status"] != "delivered":
            return job
        time.sleep(0.2)
    raise LaunchError("The Checker did not answer in time")


def _score_with_real_workers(count: int) -> int:
    """The same attack at any size, worked out with the scoring rules alone."""

    def receipt(
        number: int, worker: str, kind: ReceiptKind = ReceiptKind.JOB, boss: str | None = None
    ) -> Receipt:
        return Receipt(
            receipt_id=f"{worker}-{kind}-{number}",
            kind=kind,
            worker=worker,
            worker_owner=f"{worker} owner",
            passed=True,
            requester=boss,
            requester_owner=f"{boss} owner" if boss else None,
            requester_is_teacher=boss == "teacher",
            checker="checker" if kind is ReceiptKind.JOB else None,
        )

    history = [receipt(n, "checker", ReceiptKind.EXAM) for n in range(2)]
    history.append(receipt(0, "mallory", ReceiptKind.EXAM))
    history += [receipt(n, f"fake{n}", boss="teacher") for n in range(count)]
    history += [receipt(n, "mallory", boss=f"fake{n}") for n in range(count)]
    return standings(history)["mallory"].score
