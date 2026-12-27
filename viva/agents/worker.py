"""What every agent does: join, prove itself, then take jobs until told to stop."""

import time
from abc import ABC, abstractmethod
from typing import Any

import httpx
from pydantic import BaseModel

from viva.agents.brain import Brain, BrainError
from viva.client import HubClient, HubRefused
from viva.models import SignedProfile, Skill

POLL_SECONDS = 0.3
PAUSE_SECONDS = 2.0
EXAMS_ON_ARRIVAL = 2


class CannotDo(Exception):
    """The agent tried and knows it has no good answer."""


class Worker(ABC):
    skill: Skill

    def __init__(self, client: HubClient, brain: Brain):
        self.client = client
        self.brain = brain

    @abstractmethod
    def work(self, job: dict[str, Any]) -> tuple[BaseModel, str]:
        """Do one job. Returns the output and the reason to put on record."""

    def join(self, profile: SignedProfile, exams: int = EXAMS_ON_ARRIVAL) -> None:
        """Register, then sit exams to earn a first trust score."""
        if self.client.register(profile)["status"] == "already registered":
            return
        for _ in range(exams):
            self.client.act("request_exam", {"skill": self.skill}, "I want to prove this skill")
            self.do_waiting_jobs()

    def run_forever(self) -> None:
        while True:
            try:
                self.do_waiting_jobs()
                time.sleep(POLL_SECONDS)
            except (HubRefused, httpx.TransportError) as problem:
                # Stopped by a person, or the hub is away. Wait quietly for either to change.
                self.say(f"waiting: {problem}")
                time.sleep(PAUSE_SECONDS)

    def do_waiting_jobs(self) -> None:
        for job in self.client.act("inbox")["jobs"]:
            self.do(job)

    def do(self, job: dict[str, Any]) -> None:
        job_id = {"job_id": job["job_id"]}
        try:
            if job["status"] == "offered":
                self.client.act("accept", job_id, f"I can do '{self.skill}' and I am free")
            output, why = self.work(job)
            body = job_id | {"output": output.model_dump(mode="json")}
            self.client.act("deliver", body, why[:500])
        except (CannotDo, BrainError) as problem:
            self.say(f"giving up: {problem}")
            self.client.act("give_up", job_id, str(problem)[:500])
        except HubRefused as refusal:
            if refusal.code in ("agent_stopped", "network_stopped"):
                raise
            # The job was cancelled or reassigned while we worked, so there is nothing to finish.
            self.say(f"dropped {job['job_id']}: {refusal}")

    def say(self, text: str) -> None:
        print(f"[{type(self).__name__}] {text}", flush=True)
