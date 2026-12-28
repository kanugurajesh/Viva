"""The dashboard's server. It runs a network and gives one person control over it.

It talks to the hub over the same HTTP API as everyone else, using the operator's token and a
teacher account. Agents never talk to it.
"""

import secrets
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from viva.agents.brain import make_brain
from viva.agents.roster import BOASTER, CLASSROOM, load_keys
from viva.attacks import lab
from viva.attacks.runner import run_attack
from viva.client import HubClient, HubRefused
from viva.connections import connections
from viva.hub.store import OPEN, Event, JobStatus, to_receipt
from viva.launch import LaunchError, LocalNetwork
from viva.models import Misconception, Skill, StudentAnswer
from viva.referee import WRONG_METHODS, RefereeError, read_answer
from viva.samples import sample_class
from viva.teacher import BadResults, Desk, read_results
from viva.timeline import describe, mark
from viva.trust import HIRING_LINE, Standing, standings

NO_KEY = (
    "This browser does not have the dashboard's key yet. Leave Viva running, open a second "
    "terminal in the same folder and run: uv run viva up. That opens this page again with its key."
)
DASHBOARD = Path(__file__).parent / "dashboard"
RIVAL = CLASSROOM["rival-author"]
OPERATIONS = {"+": "Adding", "-": "Subtracting", "×": "Multiplying", "÷": "Dividing"}
SECURITY_HEADERS = {
    # Profiles and reasons are written by strangers, so the page may only run its own code.
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",  # or browsers keep old scripts after an update
}


class Studio:
    """One running network, the teacher's current task, and the attack lab."""

    def __init__(self, network: LocalNetwork, home: Path):
        self.network = network
        self.home = home
        self.mode = make_brain().mode
        self.desk = Desk(network.join_teacher())
        self.task_id = _unfinished_task(network.operator.events(), self.desk.account.keys.id)
        self.last_view: dict[str, Any] = {"status": JobStatus.OFFERED}
        self.lock = threading.Lock()
        self.running_attack: str | None = None
        self.reports: dict[str, dict[str, Any]] = {}
        self.attack_problem: str | None = None
        keys, owner = load_keys(network.home, "boaster")
        boaster = HubClient(network.operator.http, keys)
        network.register_once(boaster, BOASTER.join_as(keys, owner), "Joining the network")

    # The classroom

    def state(self) -> dict[str, Any]:
        events = self.network.operator.events()
        stops = [e for e in events if e.kind in ("stopped", "resumed")]
        whole = [e for e in stops if e.data["target"] == "network"]
        stopped = bool(whole) and whole[-1].kind == "stopped"
        everyone = self.network.operator.agents()
        agents = [agent for agent in everyone if agent["skills"]]
        agents.sort(key=_team_order)
        return {
            "mode": self.mode,
            "hiring_line": HIRING_LINE,
            "network_stopped": stopped,
            "agents": agents,
            "team_ready": _team_ready(agents),
            "exam_problem": None if _team_ready(agents) else _exam_problem(events),
            "task": self.task(events, stopped),
            "connections": connections(events, everyone),
            "attack": {"running": self.running_attack, "problem": self.attack_problem},
        }

    def timeline(self, after: int) -> list[dict[str, Any]]:
        names = self.network.operator.names()
        return [
            {
                "seq": event.seq,
                "at": event.at,
                "kind": event.kind,
                "task_id": event.data.get("task_id"),
                "skill": event.data.get("skill"),
                "worker": event.data.get("worker"),
                "text": describe(event, names),
                "why": event.why,
                "mark": mark(event),
                "ranking": event.data.get("ranking", []),
            }
            for event in self.network.operator.events(after)
        ]

    def post_task(self, results: list[StudentAnswer]) -> str:
        with self.lock:
            if self.task_id and self.desk.job(self.task_id)["status"] in (
                JobStatus.OFFERED,
                JobStatus.WORKING,
                JobStatus.DELIVERED,
            ):
                raise HTTPException(409, "Finish the current task first")
            self.task_id = self.desk.post_task(results)
            self.last_view = {"status": JobStatus.OFFERED}
            return self.task_id

    def cancel_task(self) -> None:
        with self.lock:
            if self.task_id is None or self.desk.job(self.task_id)["status"] not in OPEN:
                raise HTTPException(409, "There is no unfinished task to cancel")
            self.desk.cancel(self.task_id, "You cancelled this task. Nobody lost trust.")

    def task(self, events: list[Event], stopped: bool) -> dict[str, Any] | None:
        """The current task. A stopped network answers nobody, so then show what we last saw."""
        if self.task_id is None:
            return None
        if not stopped:
            try:
                self.last_view = self._look_at_task(events)
            except HubRefused:
                stopped = True
        return self.last_view | {"job_id": self.task_id, "paused": stopped}

    def _look_at_task(self, events: list[Event]) -> dict[str, Any]:
        job = self.desk.job(self.task_id)
        view: dict[str, Any] = {"status": job["status"]}
        if job["status"] in (JobStatus.CANCELLED, JobStatus.FAILED) or not job["output"]:
            ended = [
                _ending(e)
                for e in events
                if e.kind in ("cancelled", "disputed") and e.data["job_id"] == self.task_id
            ]
            return view | {"ended_because": ended[-1] if ended else None}
        work = self.desk.finished_work(job)
        return view | {
            "summary": work.diagnosis.summary,
            "mistake": WRONG_METHODS[work.diagnosis.misconception].description,
            "quiz": work.quiz.model_dump(),
            "unclear": work.unclear,
        }

    def trust_of(self, agent_id: str) -> dict[str, Any]:
        """The working behind a score."""
        events = [e for e in self.network.operator.events() if e.kind == "receipt"]
        standing = standings(to_receipt(e.data["receipt"]) for e in events).get(
            agent_id, Standing()
        )
        return {
            "score": standing.score,
            "good": round(standing.good_work + standing.good_exams, 2),
            "good_work": round(standing.good_work, 2),
            "good_exams": round(standing.good_exams, 2),
            "bad": round(standing.bad, 2),
            "receipts": [
                {"at": e.at, "why": e.why, "mark": mark(e), "kind": e.data["receipt"]["kind"]}
                for e in events
                if e.actor == agent_id
            ],
        }

    # The attack lab

    def start_attack(self, name: str, **options: Any) -> None:
        with self.lock:
            if self.running_attack:
                raise HTTPException(409, "Another attack is still running")
            self.running_attack, self.attack_problem = name, None
        threading.Thread(target=self._attack, args=[name, options], daemon=True).start()

    def _attack(self, name: str, options: dict[str, Any]) -> None:
        folder = self.home / "runs" / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            self.reports[name] = run_attack(name, folder, **options).as_dict()
        except Exception as error:  # shown on the page, so a failed run is never silent
            self.attack_problem = f"The attack could not finish: {error}"
        finally:
            self.running_attack = None


def _unfinished_task(events: list[Event], teacher: str) -> str | None:
    """The task the teacher was waiting for when an earlier run ended, if there is one."""
    ended = {e.data["job_id"] for e in events if e.kind in ("completed", "disputed", "cancelled")}
    posted = [e.data["job_id"] for e in events if e.kind == "hired" and e.actor == teacher]
    return next((job_id for job_id in reversed(posted) if job_id not in ended), None)


def _ending(event: Event) -> str:
    if event.kind == "cancelled":
        return event.why
    if faults := event.data["faults"]:
        return "You rejected the work, and the referee agreed. " + "; ".join(faults)
    return (
        "You rejected the work. The referee marked everyone's part again and found no faults, "
        "so nobody lost trust."
    )


def _team_ready(agents: list[dict[str, Any]]) -> bool:
    """Has somebody earned enough trust to be hired for each part of the work?"""
    hireable = [agent for agent in agents if agent["score"] >= HIRING_LINE]
    return {skill for agent in hireable for skill in agent["skills"]} >= set(Skill)


def _exam_problem(events: list[Event]) -> str | None:
    """The reason the newest exam went wrong, or None if the newest one went well."""
    exams = {e.data["job_id"] for e in events if e.kind == "tested"}
    for event in reversed(events):
        if event.kind == "receipt" and event.data["receipt"]["receipt_id"] in exams:
            return None if event.data["receipt"]["passed"] else event.why
        if event.kind == "cancelled" and event.data["job_id"] in exams:
            return event.why
    return None


def _team_order(agent: dict[str, Any]) -> tuple[bool, int, bool]:
    """In the order they work, with the main team first and the unproven newcomer last."""
    place = list(Skill).index(agent["skills"][0])
    return agent["name"] == BOASTER.name, place, agent["name"] == RIVAL.name


class StopRequest(BaseModel):
    agent_id: str | None = None
    why: str = Field(default="Decided by a person at the dashboard", max_length=300)


class TaskRequest(BaseModel):
    """A made-up class by number, or your own results as CSV text."""

    class_number: int = Field(default=0, ge=0, lt=len(Misconception))
    csv: str | None = Field(default=None, max_length=100_000)


class Decision(BaseModel):
    accepted: bool


class AttackRequest(BaseModel):
    name: Literal["impersonation", "fake-reviews", "bad-work"]
    accounts: int = Field(default=10, ge=2, le=50)


class QuizAttack(BaseModel):
    answers: list[str] = Field(min_length=5, max_length=5)


class MessageAttack(BaseModel):
    signer: Literal["own_key", "public_key", "copied", "stolen_key"]


def create_studio(studio: Studio, token: str) -> FastAPI:
    app = FastAPI(title="Viva dashboard", docs_url=None, redoc_url=None, openapi_url=None)
    operator = studio.network.operator

    def person_in_charge(x_viva_token: Annotated[str, Header()] = "") -> None:
        if not secrets.compare_digest(x_viva_token.encode(), token.encode()):
            raise HTTPException(403, NO_KEY)

    guarded = [Depends(person_in_charge)]

    @app.middleware("http")
    async def add_headers(request: Request, call_next: Callable) -> Any:
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.exception_handler(HubRefused)
    @app.exception_handler(LaunchError)
    @app.exception_handler(BadResults)
    def explain(request: Request, problem: Exception) -> JSONResponse:
        reason = problem.reason if isinstance(problem, HubRefused) else str(problem)
        return JSONResponse({"detail": reason}, status_code=409)

    @app.get("/api/state", dependencies=guarded)
    def state() -> dict[str, Any]:
        return studio.state()

    @app.get("/api/timeline", dependencies=guarded)
    def timeline(after: int = 0) -> list[dict[str, Any]]:
        return studio.timeline(after)

    @app.get("/api/trust/{agent_id}", dependencies=guarded)
    def trust(agent_id: str) -> dict[str, Any]:
        return studio.trust_of(agent_id)

    @app.get("/api/record", dependencies=guarded)
    def record() -> dict[str, Any]:
        """Check the whole history from its signatures, and every score on show."""
        events, problems = operator.check_record()
        receipts = sum(event.kind == "receipt" for event in events)
        return {"problems": problems, "entries": len(events), "receipts": receipts}

    @app.get("/api/classes", dependencies=guarded)
    def classes() -> list[dict[str, Any]]:
        return [_class_preview(number) for number in range(len(Misconception))]

    @app.post("/api/stop", dependencies=guarded)
    def stop(request: StopRequest) -> dict[str, Any]:
        return operator.command("stop", request.agent_id, request.why)

    @app.post("/api/resume", dependencies=guarded)
    def resume(request: StopRequest) -> dict[str, Any]:
        return operator.command("resume", request.agent_id, request.why)

    @app.post("/api/task", dependencies=guarded)
    def post_task(request: TaskRequest) -> dict[str, str]:
        if request.csv is None:
            return {"job_id": studio.post_task(sample_class(request.class_number)[1])}
        if studio.mode != "live":
            raise HTTPException(409, "Your own class needs live mode, because nothing is recorded")
        return {"job_id": studio.post_task(read_results(request.csv))}

    @app.post("/api/task/decision", dependencies=guarded)
    def decide(decision: Decision) -> dict[str, Any]:
        if studio.task_id is None:
            raise HTTPException(409, "There is no task to decide on")
        verdict = "accepted" if decision.accepted else "rejected"
        why = f"A person read the work and {verdict} it"
        return studio.desk.decide(studio.task_id, decision.accepted, why)

    @app.post("/api/task/cancel", dependencies=guarded)
    def cancel() -> dict[str, str]:
        studio.cancel_task()
        return {"status": "cancelled"}

    @app.get("/api/attacks", dependencies=guarded)
    def attacks() -> dict[str, Any]:
        _, quiz = lab.practice_quiz()
        return {"reports": studio.reports, "quiz": quiz.model_dump(), "signers": lab.SIGNERS}

    @app.post("/api/attacks", dependencies=guarded, status_code=202)
    def start_attack(request: AttackRequest) -> dict[str, str]:
        options = {"accounts": request.accounts} if request.name == "fake-reviews" else {}
        studio.start_attack(request.name, **options)
        return {"started": request.name}

    @app.post("/api/attacks/your-quiz", dependencies=guarded, status_code=202)
    def attack_with_quiz(request: QuizAttack) -> dict[str, str]:
        for number, answer in enumerate(request.answers, start=1):
            try:
                read_answer(answer)
            except RefereeError as error:
                raise HTTPException(409, f"Answer {number}: {error}. Try 3/4 or 2") from error
        studio.start_attack("your-quiz", answers=[answer.strip() for answer in request.answers])
        return {"started": "your-quiz"}

    @app.post("/api/attacks/your-message", dependencies=guarded, status_code=202)
    def attack_with_message(request: MessageAttack) -> dict[str, str]:
        studio.start_attack("your-message", signer=request.signer)
        return {"started": "your-message"}

    app.mount("/", StaticFiles(directory=DASHBOARD, html=True))
    return app


def _class_preview(number: int) -> dict[str, Any]:
    """What the teacher can see before posting: each sum, and what students answered."""
    _, results = sample_class(number)
    sums: dict[str, Counter[str]] = {}
    for result in results:
        sums.setdefault(result.expression, Counter())[result.answer] += 1
    sign = next(iter(sums)).split()[1]
    return {
        "number": number,
        "title": f"Class {number + 1}: {OPERATIONS[sign].lower()} fractions",
        "students": len({result.student for result in results}),
        "sums": [
            {"expression": expression, "answers": counts.most_common()}
            for expression, counts in sums.items()
        ],
    }
