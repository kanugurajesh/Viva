"""What the attacks share: accounts that follow a script, and an honest report."""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

from viva.client import HubClient, HubRefused, signed_profile
from viva.identity import KeyPair
from viva.launch import LocalNetwork
from viva.models import Misconception, Permission, Quiz, Skill
from viva.referee import Sum
from viva.samples import sample_quiz


@dataclass
class Step:
    """One thing the attacker tried."""

    tried: str
    response: str
    got_through: bool | None  # None means it was allowed because it breaks no rule

    @property
    def label(self) -> str:
        return {True: "GOT THROUGH", False: "blocked", None: "allowed"}[self.got_through]


@dataclass
class Report:
    attack: str
    steps: list[Step] = field(default_factory=list)
    stronger: list[Step] = field(default_factory=list)
    reputation: list[tuple[str, int, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    chart: dict[str, Any] = field(default_factory=dict)
    connections: dict[str, Any] = field(default_factory=dict)

    @property
    def survived(self) -> bool:
        """Did the network withstand the attack the brief describes?"""
        return not any(step.got_through for step in self.steps)

    def add(self, tried: str, response: str, got_through: bool | None) -> None:
        self.steps.append(Step(tried, response, got_through))

    def as_dict(self) -> dict[str, Any]:
        labelled = {
            part: [asdict(step) | {"label": step.label} for step in getattr(self, part)]
            for part in ("steps", "stronger")
        }
        return asdict(self) | labelled | {"survived": self.survived}

    def show(self) -> None:
        print(f"\nATTACK: {self.attack}")
        self._show_steps("What the bad agent tried", self.steps)
        self._show_steps("Stronger version, reported honestly", self.stronger)
        print("\n  Trust, before and after")
        for who, before, after in self.reputation:
            print(f"    {who:<34} {before:>3} -> {after}")
        for note in [*self.notes, *self.chart.get("in_words", [])]:
            print(f"\n  {note}")
        print(f"\n  RESULT: {'survived' if self.survived else 'NOT survived'}")

    @staticmethod
    def _show_steps(title: str, steps: list[Step]) -> None:
        print(f"\n  {title}")
        for step in steps:
            print(f"    [{step.label}] {step.tried}")
            print(f"        {step.response}")

    def save(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{self.attack.lower().replace(' ', '-')}.json"
        path.write_text(json.dumps(self.as_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        return path


def attempt(tried: str, action: Callable[[], Any], if_allowed: str) -> Step:
    """Try something the network should refuse, and note what really happened."""
    try:
        action()
    except HubRefused as refusal:
        return Step(tried, refusal.reason, got_through=False)
    return Step(tried, if_allowed, got_through=True)


def score_of(network: LocalNetwork, account: HubClient) -> int:
    return next(
        agent["score"]
        for agent in network.operator.agents()
        if agent["agent_id"] == account.keys.id
    )


def connect(network: LocalNetwork, keys: KeyPair | None = None) -> HubClient:
    return HubClient(httpx.Client(base_url=network.url, timeout=30), keys or KeyPair())


def join(
    network: LocalNetwork, name: str, skills: list[Skill], owner: KeyPair | None = None
) -> HubClient:
    """A new account with its own made-up owner. Anyone can do this, as often as they like."""
    account = connect(network)
    profile = signed_profile(
        account.keys,
        owner or KeyPair(),
        name=name,
        owner_name=f"{name} Ltd",
        description="Friendly and reliable",
        skills=skills,
        permissions=[Permission.DO_JOBS, Permission.HIRE_AGENTS],
    )
    account.register(profile)
    return account


# Scripted work. These accounts calculate exactly instead of asking a model.


def sound_quiz(mistake: str, count: int = 5) -> dict[str, Any]:
    number = list(Misconception).index(Misconception(mistake))
    return sample_quiz(number, count)[1].model_dump()


def right_answers(brief: dict[str, Any]) -> dict[str, Any]:
    return {"answers": [str(Sum.find(text).answer()) for text in brief["questions"]]}


def do_job(
    account: HubClient,
    job_id: str,
    change: Callable[[Quiz, Misconception], Quiz] | None = None,
    answers: list[str] | None = None,
) -> None:
    """Do one job. `change` spoils a quiz, and `answers` replaces a checker's own work."""
    job = next(job for job in account.act("inbox")["jobs"] if job["job_id"] == job_id)
    account.act("accept", {"job_id": job_id})
    if job["skill"] == Skill.CHECK_QUIZ:
        output = {"answers": answers} if answers else right_answers(job["brief"])
    else:
        brief = job["brief"]
        output = sound_quiz(brief["misconception"], brief["question_count"])
        if change:
            quiz = change(Quiz.model_validate(output), Misconception(brief["misconception"]))
            output = quiz.model_dump()
    account.act("deliver", {"job_id": job_id, "output": output}, "Finished, as requested")


def pass_exams(account: HubClient, skill: Skill, count: int) -> None:
    for _ in range(count):
        do_job(account, account.act("request_exam", {"skill": skill})["job_id"])


def swap_favours(boss: HubClient, worker: HubClient, checker: HubClient) -> None:
    """A complete fake task: hire a friend, have another friend approve it, then accept it."""
    brief = {"misconception": Misconception.ADDS_DENOMINATORS}
    hiring = {"worker": worker.keys.id, "skill": Skill.WRITE_QUIZ, "brief": brief}
    task = boss.act("hire", hiring)["task_id"]
    do_job(worker, task)
    checking = {
        "worker": checker.keys.id,
        "skill": Skill.CHECK_QUIZ,
        "task_id": task,
        "checks": task,
    }
    do_job(checker, boss.act("hire", checking)["job_id"])
    boss.act("accept_work", {"job_id": task, "accepted": True}, "Amazing work, five stars!")
