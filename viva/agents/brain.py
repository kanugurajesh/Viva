"""How agents think: one question in, one validated answer out.

LiveBrain (in gemini.py) asks Gemini. ReplayBrain returns answers recorded from earlier live
runs, so anyone can run Viva without an API key. Both check the answer against a schema, because
model output is untrusted input.
"""

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

DEFAULT_MODEL = "gemini-3.8-flash"
RECORDINGS_DIR = Path(__file__).resolve().parents[2] / "recordings"


# Replay takes longer over a quiz, so a person has time to press Stop while it is being written.
WRITING_PAUSES = 4


class BrainError(Exception):
    """The model could not give a usable answer."""


class Brain(Protocol):
    mode: str

    def ask[T: BaseModel](self, role: str, prompt: str, schema: type[T]) -> T: ...


def recording_path(folder: Path, role: str, prompt: str, schema: type[BaseModel]) -> Path:
    """Same role, prompt and answer shape means same recording."""
    shape = json.dumps(schema.model_json_schema(), sort_keys=True)
    digest = hashlib.sha256("\n".join([role, prompt, shape]).encode()).hexdigest()
    return folder / f"{role}-{digest[:16]}.json"


class ReplayBrain:
    """Replays recorded real answers. Never touches the network."""

    mode = "replay"

    def __init__(self, folder: Path = RECORDINGS_DIR, pause: float = 0):
        self.folder = folder
        self.pause = pause  # so that people can follow what is happening on screen

    def ask[T: BaseModel](self, role: str, prompt: str, schema: type[T]) -> T:
        path = recording_path(self.folder, role, prompt, schema)
        if not path.exists():
            raise BrainError(
                f"No recording for this {role} question ({path.name}). "
                "Replay only covers the bundled data; set GEMINI_API_KEY to run live."
            )
        time.sleep(self.pause * (WRITING_PAUSES if role == "author" else 1))
        return schema.model_validate(json.loads(path.read_text(encoding="utf-8"))["answer"])


def make_brain() -> Brain:
    """Live if a key is set, otherwise replay. VIVA_MODE=replay forces replay."""
    key = os.environ.get("GEMINI_API_KEY", "")
    if key and os.environ.get("VIVA_MODE") != "replay":
        # Loaded only when needed: the SDK is large, and replay mode does not use it.
        from viva.agents.gemini import LiveBrain

        return LiveBrain(key, os.environ.get("VIVA_MODEL") or DEFAULT_MODEL)
    return ReplayBrain(pause=float(os.environ.get("VIVA_REPLAY_PAUSE", "0")))
