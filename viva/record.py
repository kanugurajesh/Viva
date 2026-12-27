"""Records real model answers for everything the bundled data can ask.

Replay mode then works without an API key. Each answer comes from the same prompts the agents
use, and is stored as the model gave it, right or wrong.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from viva.agents.author import Author
from viva.agents.brain import (
    DEFAULT_MODEL,
    RECORDINGS_DIR,
    BrainError,
    ReplayBrain,
    recording_path,
)
from viva.agents.checker import Checker
from viva.agents.diagnoser import Diagnoser, Findings, Plan
from viva.agents.gemini import LiveBrain
from viva.agents.worker import CannotDo
from viva.attacks import sabotage
from viva.attacks.common import sound_quiz
from viva.evaluate import MESSY_CLASSES
from viva.hub.seeds import BANK_SIZE, seed_contents
from viva.models import CheckBrief, Misconception, Quiz, QuizBrief, Skill, StudentAnswer
from viva.samples import messy_class, sample_class
from viva.teacher import GOAL

PARALLEL_CALLS = 6


class ThriftyBrain:
    """Reuses a recording if there is one, and otherwise asks the live model and records it."""

    mode = "record"

    def __init__(self, live: LiveBrain, redo: bool):
        self.live = live
        self.redo = redo
        self.replay = ReplayBrain(live.folder)
        self.asked = 0
        self._lock = threading.Lock()

    def ask(self, role, prompt, schema):
        if not self.redo and recording_path(self.live.folder, role, prompt, schema).exists():
            return self.replay.ask(role, prompt, schema)
        answer = self.live.ask(role, prompt, schema)
        with self._lock:
            self.asked += 1
        return answer


def record_all(redo: bool = False) -> int:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise BrainError("Recording needs GEMINI_API_KEY")
    live = LiveBrain(key, os.environ.get("VIVA_MODEL") or DEFAULT_MODEL, record=True)
    brain = ThriftyBrain(live, redo)

    def write_then_check(mistake: Misconception) -> None:
        brief = QuizBrief(misconception=mistake)
        quiz, _ = Author(None, brain).work({"brief": brief.model_dump()})
        attack_quiz = Quiz.model_validate(sound_quiz(mistake))
        for version in (
            quiz,
            sabotage.one_off_target(quiz, mistake),
            sabotage.nonsense_stories(quiz, mistake),
            sabotage.nonsense_stories(attack_quiz, mistake),
        ):
            questions = [question.text for question in version.questions]
            check(CheckBrief(misconception=mistake, questions=questions).model_dump())

    def check(brief: dict) -> None:
        Checker(None, brain).work({"brief": brief})

    def diagnose(results: list[StudentAnswer]) -> None:
        brain.ask("diagnoser", Diagnoser.diagnose_prompt(results), Findings)

    def plan(mistake: Misconception) -> None:
        brain.ask("planner", Diagnoser.plan_prompt(GOAL, mistake), Plan)

    failures = 0
    with ThreadPoolExecutor(PARALLEL_CALLS) as pool:
        tasks = [pool.submit(write_then_check, mistake) for mistake in Misconception]
        tasks += [pool.submit(plan, mistake) for mistake in Misconception]
        tasks += [pool.submit(diagnose, sample_class(n)[1]) for n in range(BANK_SIZE)]
        tasks += [pool.submit(diagnose, messy_class(n)) for n in range(MESSY_CLASSES)]
        tasks += [
            pool.submit(check, seed_contents(Skill.CHECK_QUIZ, number)[0])
            for number in range(BANK_SIZE)
        ]
        for done, task in enumerate(as_completed(tasks), start=1):
            problem = task.exception()
            if isinstance(problem, (BrainError, CannotDo)):
                failures += 1
                print(f"[{done}/{len(tasks)}] not recorded: {problem}", flush=True)
            elif problem:
                raise problem
            else:
                print(f"[{done}/{len(tasks)}] ok", flush=True)
    print(f"Asked the model {brain.asked} times. Recordings are in {RECORDINGS_DIR}")
    return 1 if failures else 0
