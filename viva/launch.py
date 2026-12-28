"""Starts a whole network on this computer: one hub, and each agent in its own process."""

import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from viva.agents.roster import TEACHER, Member, load_keys
from viva.audit import audit, score_problems
from viva.client import HubClient
from viva.hub.store import Event
from viva.models import SignedProfile
from viva.trust import HIRING_LINE

START_TIMEOUT_SECONDS = 30
READY_TIMEOUT_SECONDS = 600


class LaunchError(Exception):
    """Part of the network did not start."""


def token_in(home: Path) -> str:
    """The secret that proves a command comes from the person in charge."""
    path = home / "operator.token"
    if not path.exists():
        home.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(24))
    return path.read_text().strip()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def is_listening(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


class Operator:
    """The person in charge: sees everything, and can stop anything."""

    def __init__(self, url: str, token: str):
        self.http = httpx.Client(base_url=url, headers={"X-Operator-Token": token}, timeout=30)

    def events(self, after: int = 0) -> list[Event]:
        response = self.http.get("/operator/events", params={"after": after})
        return [Event(**event) for event in response.raise_for_status().json()]

    def agents(self) -> list[dict]:
        return self.http.get("/agents").raise_for_status().json()

    def check_record(self, last_seen: str | None = None) -> tuple[list[Event], list[str]]:
        """The whole record, and every problem in it or in the scores on show."""
        events, agents = self.events(), self.agents()
        # An entry may land between those two requests. Then the scores belong to a newer record.
        while newer := self.events(after=events[-1].seq if events else 0):
            events, agents = events + newer, self.agents()
        return events, audit(events, last_seen) + score_problems(events, agents)

    def names(self) -> dict[str, str]:
        return {agent["agent_id"]: agent["name"] for agent in self.agents()}

    def command(self, command: str, agent_id: str | None, why: str) -> dict:
        response = self.http.post(f"/operator/{command}", json={"agent_id": agent_id, "why": why})
        if response.status_code == 404:
            raise LaunchError(response.json()["detail"])
        return response.raise_for_status().json()


class LocalNetwork:
    """Use with `with`. Everything it started is ended on the way out."""

    def __init__(
        self,
        home: Path,
        members: dict[str, Member],
        surprise_rate: float = 0.25,
        replay_pause: float = 0,
    ):
        self.home = home
        self.members = members
        self.url = f"http://127.0.0.1:{free_port()}"
        self.environment = os.environ | {
            "VIVA_HOME": str(home),
            "VIVA_HUB": self.url,
            "VIVA_SURPRISE_RATE": str(surprise_rate),
            "VIVA_REPLAY_PAUSE": str(replay_pause),
            "PYTHONIOENCODING": "utf-8",
        }
        self.processes: dict[str, subprocess.Popen] = {}

    def __enter__(self) -> "LocalNetwork":
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "hub.url").write_text(self.url)
        self.operator = Operator(self.url, token_in(self.home))
        try:
            self._start("hub", "hub")
            self._wait_until("the hub to answer", self._hub_answers)
            for role in self.members:
                self._start(role, "agent", role)
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *problem: object) -> None:
        self.close()

    def close(self) -> None:
        for process in self.processes.values():
            process.terminate()
        for process in self.processes.values():
            process.wait(timeout=10)
        self.operator.http.close()

    def end(self, role: str) -> None:
        """Switch one agent's program off, for example because its owner shut it down."""
        process = self.processes.pop(role)
        process.terminate()
        process.wait(timeout=10)

    def _start(self, name: str, *command: str) -> None:
        with (self.home / f"{name}.log").open("w", encoding="utf-8") as log:
            self.processes[name] = subprocess.Popen(
                [sys.executable, "-m", "viva.cli", *command],
                env=self.environment,
                stdout=log,
                stderr=subprocess.STDOUT,
            )

    def _hub_answers(self) -> bool:
        try:
            return self.operator.http.get("/agents").is_success
        except httpx.TransportError:
            return False

    def _wait_until(self, what: str, ready) -> None:
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            self.check_alive()
            if ready():
                return
            time.sleep(0.1)
        raise LaunchError(f"Gave up waiting for {what}. See the logs in {self.home}")

    def check_alive(self) -> None:
        for name, process in self.processes.items():
            if process.poll() is not None:
                raise LaunchError(f"'{name}' ended early. See {self.home / f'{name}.log'}")

    def wait_until_ready(self, on_wait: Callable[[], None] = lambda: None) -> None:
        """Wait until every agent has finished its arrival exams and can be hired."""
        exams_expected = sum(m.program.exams_on_arrival for m in self.members.values())
        deadline = time.monotonic() + READY_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            self.check_alive()
            on_wait()
            exams = sum(event.kind == "receipt" for event in self.operator.events())
            ready = [agent for agent in self.operator.agents() if agent["score"] >= HIRING_LINE]
            if exams >= exams_expected and len(ready) >= len(self.members):
                return
            time.sleep(0.2)
        raise LaunchError(f"The agents did not earn enough trust. See the logs in {self.home}")

    def join_teacher(self) -> HubClient:
        """A made-up teacher account, approved by the operator."""
        keys, owner = load_keys(self.home, "teacher")
        teacher = HubClient(httpx.Client(base_url=self.url, timeout=30), keys)
        self.register_once(teacher, TEACHER.join_as(keys, owner), "I have a class that needs help")
        if not self._profile_of(teacher)["is_teacher"]:
            self.operator.command("approve-teacher", keys.id, "Made-up teacher for this demo")
        return teacher

    def register_once(self, account: HubClient, profile: SignedProfile, why: str) -> None:
        """Accounts from an earlier run are still members. A stopped network admits nobody, so
        asking again would keep a network that a person stopped from ever starting."""
        if self._profile_of(account) is None:
            account.register(profile, why)

    def _profile_of(self, account: HubClient) -> dict | None:
        everyone = self.operator.agents()
        return next((a for a in everyone if a["agent_id"] == account.keys.id), None)
