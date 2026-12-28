"""Everything the hub remembers, in one SQLite file.

The event log is hash-chained: each entry includes the hash of the one before it, so changing
or removing an earlier entry breaks every hash after it.
"""

import hashlib
import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from enum import StrEnum
from typing import Any

from viva.identity import canonical
from viva.models import Profile, SignedProfile, Skill
from viva.trust import Receipt, ReceiptKind

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    name_key TEXT UNIQUE NOT NULL,
    signed_profile TEXT NOT NULL,
    stopped INTEGER NOT NULL DEFAULT 0,
    is_teacher INTEGER NOT NULL DEFAULT 0,
    revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    skill TEXT NOT NULL,
    requester TEXT,
    worker TEXT NOT NULL,
    brief TEXT NOT NULL,
    student_results TEXT NOT NULL,
    checks TEXT,
    status TEXT NOT NULL,
    delivery TEXT
);
CREATE TABLE IF NOT EXISTS nonces (
    sender TEXT, nonce TEXT, sent_at INTEGER NOT NULL, PRIMARY KEY (sender, nonce)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY,
    at INTEGER NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT,
    why TEXT NOT NULL,
    data TEXT NOT NULL,
    previous_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
"""
FIRST_HASH = "0" * 64


def now_ms() -> int:
    return time.time_ns() // 1_000_000


@dataclass(frozen=True)
class Agent:
    agent_id: str
    profile: Profile
    stopped: bool
    is_teacher: bool
    revoked: bool

    @property
    def owner(self) -> str:
        return self.profile.owner_key


class JobStatus(StrEnum):
    OFFERED = "offered"
    WORKING = "working"
    DELIVERED = "delivered"  # waiting to be checked or accepted
    PASSED = "passed"
    FAILED = "failed"
    CANCELLED = "cancelled"


OPEN = (JobStatus.OFFERED, JobStatus.WORKING)


@dataclass(frozen=True)
class Job:
    """One piece of work. A task is a first job plus any jobs hired under it."""

    job_id: str
    task_id: str
    kind: ReceiptKind
    skill: Skill
    requester: str | None
    worker: str
    brief: dict[str, Any]
    student_results: list[dict[str, str]] = field(default_factory=list)
    checks: str | None = None
    status: JobStatus = JobStatus.OFFERED
    delivery: dict[str, Any] | None = None

    @property
    def output(self) -> dict[str, Any]:
        """What the worker handed in, taken from its signed message."""
        return self.delivery["body"]["output"] if self.delivery else {}

    @property
    def is_first(self) -> bool:
        return self.job_id == self.task_id


@dataclass(frozen=True)
class Event:
    seq: int
    at: int
    kind: str
    actor: str | None
    why: str
    data: dict[str, Any]
    previous_hash: str
    hash: str = ""

    def digest(self) -> str:
        contents = asdict(self)
        del contents["hash"]
        return hashlib.sha256(canonical(contents)).hexdigest()


def first_broken(events: list[Event]) -> int | None:
    """Position of the first entry that was edited, or that follows a removed one."""
    previous = FIRST_HASH
    for position, event in enumerate(events, start=1):
        intact = event.digest() == event.hash and event.previous_hash == previous
        if event.seq != position or not intact:
            return position
        previous = event.hash
    return None


class Store:
    def __init__(self, path: str = ":memory:", clock: Callable[[], int] = now_ms):
        self.clock = clock
        self._lock = threading.RLock()
        self._depth = 0
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """One caller at a time, all or nothing. A stop can never land halfway through an action."""
        with self._lock:
            outermost = self._depth == 0
            if outermost:
                self._db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                if outermost:
                    self._db.execute("ROLLBACK")
                raise
            else:
                if outermost:
                    self._db.execute("COMMIT")
            finally:
                self._depth -= 1

    def _rows(self, sql: str, *values: Any) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, values).fetchall()

    def _write(self, sql: str, *values: Any) -> int:
        with self.transaction():
            return self._db.execute(sql, values).rowcount

    # Agents

    def agent(self, agent_id: str) -> Agent | None:
        rows = self._rows("SELECT * FROM agents WHERE agent_id = ?", agent_id)
        return _to_agent(rows[0]) if rows else None

    def agents(self) -> list[Agent]:
        return [_to_agent(row) for row in self._rows("SELECT * FROM agents ORDER BY rowid")]

    def name_holder(self, name_key: str) -> str | None:
        rows = self._rows("SELECT agent_id FROM agents WHERE name_key = ?", name_key)
        return rows[0]["agent_id"] if rows else None

    def save_agent(self, agent_id: str, name_key: str, signed: SignedProfile) -> None:
        self._write(
            """INSERT INTO agents (agent_id, name_key, signed_profile) VALUES (?, ?, ?)
               ON CONFLICT (agent_id) DO UPDATE
               SET name_key = excluded.name_key, signed_profile = excluded.signed_profile""",
            agent_id,
            name_key,
            signed.model_dump_json(),
        )

    def set_agent_stopped(self, agent_id: str, stopped: bool) -> bool:
        """Returns False if there is no such agent."""
        sql = "UPDATE agents SET stopped = ? WHERE agent_id = ?"
        return self._write(sql, int(stopped), agent_id) == 1

    def set_teacher(self, agent_id: str) -> bool:
        """Returns False if there is no such account."""
        return self._write("UPDATE agents SET is_teacher = 1 WHERE agent_id = ?", agent_id) == 1

    def revoke_agent(self, agent_id: str) -> None:
        self._write("UPDATE agents SET revoked = 1 WHERE agent_id = ?", agent_id)

    def release_name(self, agent_id: str) -> None:
        """Let another agent use this one's name."""
        self._write("UPDATE agents SET name_key = agent_id WHERE agent_id = ?", agent_id)

    # Jobs

    def add_job(self, job: Job) -> None:
        self._write(
            "INSERT INTO jobs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            job.job_id,
            job.task_id,
            job.kind,
            job.skill,
            job.requester,
            job.worker,
            json.dumps(job.brief),
            json.dumps(job.student_results),
            job.checks,
            job.status,
        )

    def job(self, job_id: str) -> Job | None:
        rows = self._rows("SELECT * FROM jobs WHERE job_id = ?", job_id)
        return _to_job(rows[0]) if rows else None

    def jobs_in_task(self, task_id: str) -> list[Job]:
        rows = self._rows("SELECT * FROM jobs WHERE task_id = ? ORDER BY rowid", task_id)
        return [_to_job(row) for row in rows]

    def jobs_of(self, worker: str) -> list[Job]:
        rows = self._rows("SELECT * FROM jobs WHERE worker = ? ORDER BY rowid", worker)
        return [_to_job(row) for row in rows]

    def set_job_status(self, job_id: str, status: JobStatus) -> None:
        self._write("UPDATE jobs SET status = ? WHERE job_id = ?", status, job_id)

    def save_delivery(self, job_id: str, delivery: dict[str, Any]) -> None:
        sql = "UPDATE jobs SET status = ?, delivery = ? WHERE job_id = ?"
        self._write(sql, JobStatus.DELIVERED, json.dumps(delivery), job_id)

    # Receipts live in the event log, so they share its protection against tampering

    def add_receipt(
        self, receipt: Receipt, why: str, evidence: list[dict[str, Any]], **data: Any
    ) -> None:
        """`evidence` holds the signed messages that prove what happened."""
        fields = {"receipt": asdict(receipt), "evidence": evidence} | data
        self.log("receipt", receipt.worker, why, **fields)

    def receipts(self) -> list[Receipt]:
        rows = self._rows("SELECT data FROM events WHERE kind = 'receipt' ORDER BY seq")
        return [to_receipt(json.loads(row["data"])["receipt"]) for row in rows]

    # The whole network

    def network_stopped(self) -> bool:
        return bool(self._rows("SELECT 1 FROM settings WHERE key = 'network_stopped'"))

    def set_network_stopped(self, stopped: bool) -> None:
        if stopped:
            self._write("INSERT OR REPLACE INTO settings VALUES ('network_stopped', '1')")
        else:
            self._write("DELETE FROM settings WHERE key = 'network_stopped'")

    # Replay protection

    def use_nonce(self, sender: str, nonce: str, sent_at: int, forget_before: int) -> bool:
        """Returns False if this sender already used the nonce."""
        with self.transaction():
            self._write("DELETE FROM nonces WHERE sent_at < ?", forget_before)
            sql = "INSERT OR IGNORE INTO nonces VALUES (?, ?, ?)"
            return self._write(sql, sender, nonce, sent_at) == 1

    def last_heard(self, sender: str) -> int:
        """When this sender's newest message was sent. 0 if it has been quiet for a minute."""
        rows = self._rows("SELECT MAX(sent_at) AS at FROM nonces WHERE sender = ?", sender)
        return rows[0]["at"] or 0

    # The event log

    def log(self, kind: str, actor: str | None = None, why: str = "", **data: Any) -> Event:
        with self.transaction():
            last = self._rows("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1")
            seq, previous = (last[0]["seq"] + 1, last[0]["hash"]) if last else (1, FIRST_HASH)
            event = Event(seq, self.clock(), kind, actor, why, data, previous)
            event = replace(event, hash=event.digest())
            self._write(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                event.seq,
                event.at,
                event.kind,
                event.actor,
                event.why,
                canonical(event.data).decode(),
                event.previous_hash,
                event.hash,
            )
            return event

    def events(self, after: int = 0) -> list[Event]:
        rows = self._rows("SELECT * FROM events WHERE seq > ? ORDER BY seq", after)
        return [_to_event(row) for row in rows]


def to_receipt(data: dict[str, Any]) -> Receipt:
    skill = Skill(data["skill"]) if data["skill"] else None
    return Receipt(**data | {"kind": ReceiptKind(data["kind"]), "skill": skill})


def _to_agent(row: sqlite3.Row) -> Agent:
    signed = SignedProfile.model_validate_json(row["signed_profile"])
    return Agent(
        row["agent_id"],
        signed.profile,
        bool(row["stopped"]),
        bool(row["is_teacher"]),
        bool(row["revoked"]),
    )


def _to_job(row: sqlite3.Row) -> Job:
    return Job(
        job_id=row["job_id"],
        task_id=row["task_id"],
        kind=ReceiptKind(row["kind"]),
        skill=Skill(row["skill"]),
        requester=row["requester"],
        worker=row["worker"],
        brief=json.loads(row["brief"]),
        student_results=json.loads(row["student_results"]),
        checks=row["checks"],
        status=JobStatus(row["status"]),
        delivery=json.loads(row["delivery"]) if row["delivery"] else None,
    )


def _to_event(row: sqlite3.Row) -> Event:
    return Event(
        seq=row["seq"],
        at=row["at"],
        kind=row["kind"],
        actor=row["actor"],
        why=row["why"],
        data=json.loads(row["data"]),
        previous_hash=row["previous_hash"],
        hash=row["hash"],
    )
