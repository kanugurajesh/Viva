"""Asking Gemini, with retries and a check on every answer."""

import json
import time
from pathlib import Path

from google import genai

# Private, but the SDK has no public path for these yet: googleapis/python-genai issue 3606.
# The exact SDK version is fixed in uv.lock.
from google.genai import _interactions_errors as model_errors
from pydantic import BaseModel, ValidationError

from viva.agents.brain import DEFAULT_MODEL, RECORDINGS_DIR, BrainError, recording_path

MAX_ATTEMPTS = 4
TIMEOUT_SECONDS = 90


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
