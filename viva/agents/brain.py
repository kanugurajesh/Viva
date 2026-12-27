"""How agents think: one question in, one validated answer out.

LiveBrain asks Gemini. ReplayBrain returns answers recorded from earlier live runs, so
anyone can run Viva without an API key. Both check the answer against a schema, because
model output is untrusted input.
"""

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Protocol

from google import genai
from google.genai import _interactions_errors as model_errors
from pydantic import BaseModel, ValidationError

DEFAULT_MODEL = "gemini-3.8-flash"
RECORDINGS_DIR = Path(__file__).resolve().parents[2] / "recordings"
MAX_ATTEMPTS = 4
TIMEOUT_SECONDS = 90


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

    def __init__(self, folder: Path = RECORDINGS_DIR):
        self.folder = folder

    def ask[T: BaseModel](self, role: str, prompt: str, schema: type[T]) -> T:
        path = recording_path(self.folder, role, prompt, schema)
        if not path.exists():
            raise BrainError(
                f"No recording for this {role} question ({path.name}). "
                "Replay only covers the bundled data; set GEMINI_API_KEY to run live."
            )
        return schema.model_validate(json.loads(path.read_text(encoding="utf-8"))["answer"])


class LiveBrain:
    """Asks Gemini. With `record` on, it saves each valid answer so it can be replayed."""

    mode = "live"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        folder: Path = RECORDINGS_DIR,
        record: bool = False,
    ):
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.folder = folder
        self.record = record

    def ask[T: BaseModel](self, role: str, prompt: str, schema: type[T]) -> T:
        problem = "no attempt made"
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                time.sleep(2**attempt)
            try:
                answer = schema.model_validate_json(self._generate(prompt, schema))
            except ValidationError as error:
                problem = f"answer did not match {schema.__name__}: {error.error_count()} errors"
            except (model_errors.RateLimitError, model_errors.APIConnectionError) as error:
                problem = type(error).__name__
            except model_errors.APIStatusError as error:
                if error.status_code < 500:
                    raise BrainError(f"Gemini refused the request: {error}") from error
                problem = f"Gemini server error {error.status_code}"
            else:
                if self.record:
                    self._save(role, prompt, answer)
                return answer
        raise BrainError(f"{role}: gave up after {MAX_ATTEMPTS} attempts ({problem})")

    def _generate(self, prompt: str, schema: type[BaseModel]) -> str:
        interaction = self.client.interactions.create(
            model=self.model,
            input=prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": schema.model_json_schema(),
            },
            store=False,
            timeout=TIMEOUT_SECONDS,
        )
        return interaction.output_text or ""

    def _save(self, role: str, prompt: str, answer: BaseModel) -> None:
        self.folder.mkdir(exist_ok=True)
        path = recording_path(self.folder, role, prompt, type(answer))
        record = {
            "role": role,
            "model": self.model,
            "prompt": prompt,
            "answer": answer.model_dump(),
        }
        path.write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n", "utf-8", newline="\n"
        )


def make_brain() -> Brain:
    """Live if a key is set, otherwise replay. VIVA_MODE=replay forces replay."""
    key = os.environ.get("GEMINI_API_KEY", "")
    if key and os.environ.get("VIVA_MODE") != "replay":
        return LiveBrain(key, os.environ.get("VIVA_MODEL") or DEFAULT_MODEL)
    return ReplayBrain()
