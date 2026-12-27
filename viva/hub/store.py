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
from dataclasses import asdict, dataclass
from typing import Any

from viva.identity import canonical
from viva.models import Profile, SignedProfile

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    name_key TEXT UNIQUE NOT NULL,
    signed_profile TEXT NOT NULL,
    stopped INTEGER NOT NULL DEFAULT 0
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


@dataclass(frozen=True)
class Event:
    seq: int
    at: int
    kind: str
    actor: str | None
    why: str
    data: dict[str, Any]
    previous_hash: str

    def digest(self) -> str:
        return hashlib.sha256(canonical(asdict(self))).hexdigest()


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

    # The event log

    def log(self, kind: str, actor: str | None = None, why: str = "", **data: Any) -> Event:
        with self.transaction():
            last = self._rows("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1")
            seq, previous = (last[0]["seq"] + 1, last[0]["hash"]) if last else (1, FIRST_HASH)
            event = Event(seq, self.clock(), kind, actor, why, data, previous)
            self._write(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                event.seq,
                event.at,
                event.kind,
                event.actor,
                event.why,
                canonical(event.data).decode(),
                event.previous_hash,
                event.digest(),
            )
            return event

    def events(self, after: int = 0) -> list[Event]:
        rows = self._rows("SELECT * FROM events WHERE seq > ? ORDER BY seq", after)
        return [_to_event(row) for row in rows]

    def first_broken_event(self) -> int | None:
        """Position of the first entry that was edited, or that follows a removed one."""
        previous = FIRST_HASH
        for position, row in enumerate(self._rows("SELECT * FROM events ORDER BY seq"), start=1):
            event = _to_event(row)
            intact = event.digest() == row["hash"] and event.previous_hash == previous
            if event.seq != position or not intact:
                return position
            previous = row["hash"]
        return None


def _to_agent(row: sqlite3.Row) -> Agent:
    signed = SignedProfile.model_validate_json(row["signed_profile"])
    return Agent(row["agent_id"], signed.profile, bool(row["stopped"]))


def _to_event(row: sqlite3.Row) -> Event:
    return Event(
        seq=row["seq"],
        at=row["at"],
        kind=row["kind"],
        actor=row["actor"],
        why=row["why"],
        data=json.loads(row["data"]),
        previous_hash=row["previous_hash"],
    )
