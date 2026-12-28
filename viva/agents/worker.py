"""What every agent does: join, prove itself, then take jobs until told to stop."""

import time
from abc import ABC, abstractmethod
from typing import Any

import httpx
from pydantic import BaseModel

from viva.agents.brain import Brain, BrainError
from viva.client import HubClient, HubRefused
from viva.models import SignedProfile, Skill
from viva.trust import HIRING_LINE

POLL_SECONDS = 0.3
PAUSE_SECONDS = 2.0
MAX_EXAMS = 5
FIRST_RETRY_SECONDS = 5.0
LONGEST_RETRY_SECONDS = 60.0
STOPPED = ("agent_stopped", "network_stopped")


class CannotDo(Exception):
    """The agent tried and knows it has no good answer."""


class Worker(ABC):
    skill: Skill
    exams_on_arrival = 2

    def __init__(self, client: HubClient, brain: Brain):
        self.client = client
        self.brain = brain
        self.exam: str | None = None  # the one it is sitting now
        self.exams_planned = 0
        self.exams_finished = 0
        self.proven = False
        self.retry_seconds = FIRST_RETRY_SECONDS
        self.next_exam_at = 0.0

    @abstractmethod
    def work(self, job: dict[str, Any]) -> tuple[BaseModel, str]:
        """Do one job. Returns the output and the reason to put on record."""

    def join(self, profile: SignedProfile) -> None:
        """Register. Newcomers then plan the exams that earn a first trust score."""
        if self.client.register(profile)["status"] == "registered":
            self.exams_planned = self.exams_on_arrival

    def run_forever(self, profile: SignedProfile) -> None:
        joined = False
        while True:
            try:
                if not joined:
                    self.join(profile)
                    joined = True
                self.take_turn()
                time.sleep(POLL_SECONDS)
            except (HubRefused, httpx.TransportError) as problem:
                if not joined and isinstance(problem, HubRefused) and problem.code not in STOPPED:
                    raise  # the network does not want this profile, so waiting will not help
                # Stopped by a person, or the hub is away. Wait quietly for either to change.
                self.say(f"waiting: {problem}")
                time.sleep(PAUSE_SECONDS)

    def take_turn(self) -> None:
        """Do any waiting jobs, then ask for an exam if one is still needed."""
        delivered = self.do_waiting_jobs()
        if self.exam:
            self._note_exam_result(finished=self.exam in delivered)
        if time.monotonic() >= self.next_exam_at and self._needs_exam():
            why = "I want to prove this skill"
            self.exam = self.client.act("request_exam", {"skill": self.skill}, why)["job_id"]

    def _note_exam_result(self, finished: bool) -> None:
        self.exam = None
        if finished:
            self.exams_finished += 1
            self.retry_seconds = FIRST_RETRY_SECONDS
            return
        # The model gave no answer, perhaps because it is overloaded. Leave longer gaps each time.
        self.next_exam_at = time.monotonic() + self.retry_seconds
        self.retry_seconds = min(2 * self.retry_seconds, LONGEST_RETRY_SECONDS)

    def _needs_exam(self) -> bool:
        """The planned exams first, then a few more if they did not earn enough trust."""
        if self.exams_finished < self.exams_planned:
            return True
        if self.proven or self.exams_finished >= MAX_EXAMS:
            return False
        self.proven = self.client.my_score() >= HIRING_LINE
        return not self.proven

    def do_waiting_jobs(self) -> set[str]:
        """Returns the jobs it handed in."""
        return {job["job_id"] for job in self.client.act("inbox")["jobs"] if self.do(job)}

    def do(self, job: dict[str, Any]) -> bool:
        """Try one job. Returns whether the work was handed in."""
        job_id = {"job_id": job["job_id"]}
        try:
            if job["status"] == "offered":
                self.client.act("accept", job_id, "This is my skill, and I am free")
            output, why = self.work(job)
            body = job_id | {"output": output.model_dump(mode="json")}
            self.client.act("deliver", body, why[:500])
            return True
        except (CannotDo, BrainError) as problem:
            self.say(f"giving up: {problem}")
            self.client.act("give_up", job_id, str(problem)[:500])
        except HubRefused as refusal:
            if refusal.code in STOPPED:
                raise
            # The job was cancelled or reassigned while we worked, so there is nothing to finish.
            self.say(f"dropped {job['job_id']}: {refusal}")
        return False

    def say(self, text: str) -> None:
        print(f"[{type(self).__name__}] {text}", flush=True)
