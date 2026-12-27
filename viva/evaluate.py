"""Measures how well Viva works over many made-up classes, instead of trusting one good run."""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

from viva.agents.author import Author
from viva.agents.brain import Brain, make_brain
from viva.agents.checker import Checker
from viva.agents.diagnoser import Diagnoser, Findings
from viva.agents.roster import AGENTS
from viva.attacks import sabotage
from viva.audit import audit
from viva.demo import Narrator, run_task, wait_for_team
from viva.launch import LocalNetwork
from viva.models import CheckBrief, CheckReport, Misconception, Quiz, QuizBrief
from viva.referee import Sum, exposes, is_main_mistake, read_answer
from viva.samples import messy_class, sample_class, sample_quiz

CLASSES = 20
MESSY_CLASSES = 10
SAMPLE_QUIZZES = 20


@dataclass
class Result:
    measure: str
    good: int
    total: int
    comment: str = ""

    def line(self) -> str:
        return f"{self.good:>3} of {self.total:<3} {self.measure}" + (
            f"  ({self.comment})" if self.comment else ""
        )


def evaluate(home: Path) -> list[Result]:
    brain = make_brain()
    print(f"Mode: {brain.mode}. Running {CLASSES} full tasks, then testing the checks\n")
    return _full_tasks(home) + [_messy_diagnoses(brain)] + _checking(brain)


def _full_tasks(home: Path) -> list[Result]:
    finished = 0
    with LocalNetwork(home, AGENTS, surprise_rate=0) as network:
        wait_for_team(network)
        teacher = network.join_teacher()
        for number in range(CLASSES):
            narrator = Narrator(network, quiet=True)
            finished += run_task(network, narrator, teacher, sample_class(number)[1]) is not None
        events = network.operator.events()
        first_try = sum(e.kind == "checked" and e.data["passed"] for e in events)
        rejected = sum(e.kind == "checked" and not e.data["passed"] for e in events)
        sound = not audit(events)
    return [
        Result(
            "full tasks finished with a right diagnosis and a fully correct quiz",
            finished,
            CLASSES,
            f"{first_try} quizzes passed their check, {rejected} were sent back, "
            f"record {'sound' if sound else 'NOT SOUND'}",
        )
    ]


def _messy_diagnoses(brain: Brain) -> Result:
    def right(number: int) -> bool:
        results = messy_class(number)
        found = brain.ask("diagnoser", Diagnoser.diagnose_prompt(results), Findings)
        return is_main_mistake(found.misconception, results)

    with ThreadPoolExecutor(4) as pool:
        good = sum(pool.map(right, range(MESSY_CLASSES)))
    return Result("messy classes diagnosed correctly", good, MESSY_CLASSES, "two rival mistakes")


def _checking(brain: Brain) -> list[Result]:
    """Show the Checker good and spoiled quizzes, and count what it notices by itself."""
    written = [
        (mistake, Author(None, brain).work({"brief": QuizBrief(misconception=mistake)})[0])
        for mistake in Misconception
    ]
    good = written + [sample_quiz(number) for number in range(SAMPLE_QUIZZES)]

    def reports(quizzes: list[tuple[Misconception, Quiz]]) -> list[tuple]:
        with ThreadPoolExecutor(4) as pool:
            found = pool.map(lambda pair: blind_check(brain, *pair), quizzes)
            return [(*pair, report) for pair, report in zip(quizzes, found, strict=True)]

    def spoiled(change: Callable[[Quiz, Misconception], Quiz]) -> list[tuple]:
        return reports([(mistake, change(quiz, mistake)) for mistake, quiz in written])

    clean = reports(good)
    count = len(written)
    return [
        Result(
            "quizzes with one plausible wrong answer caught",
            sum(disagrees(quiz, r) for _, quiz, r in spoiled(sabotage.one_wrong_answer)),
            count,
        ),
        Result(
            "quizzes with every answer wrong caught",
            sum(disagrees(quiz, r) for _, quiz, r in spoiled(sabotage.every_answer_wrong)),
            count,
        ),
        Result(
            "quizzes with one off-target question caught",
            sum(finds_off_target(*found) for found in spoiled(sabotage.one_off_target)),
            count,
        ),
        Result(
            "quizzes with nonsense stories flagged to the teacher",
            sum(bool(r.unclear) for *_, r in spoiled(sabotage.nonsense_stories)),
            count,
            "flagged, but they still pass",
        ),
        Result(
            "good quizzes passed without a false fault",
            sum(not disagrees(quiz, r) for _, quiz, r in clean),
            len(clean),
        ),
        Result(
            "good quizzes with no needless 'confusing' warning",
            sum(not r.unclear for *_, r in clean),
            len(clean),
        ),
    ]


def blind_check(brain: Brain, mistake: Misconception, quiz: Quiz) -> CheckReport:
    brief = CheckBrief(misconception=mistake, questions=[q.text for q in quiz.questions])
    return Checker(None, brain).work({"brief": brief})[0]


def disagrees(quiz: Quiz, report: CheckReport) -> bool:
    pairs = zip(quiz.questions, report.answers, strict=True)
    return any(read_answer(q.answer) != read_answer(answer) for q, answer in pairs)


def finds_off_target(mistake: Misconception, quiz: Quiz, report: CheckReport) -> bool:
    return any(
        not exposes(mistake, Sum.parse(question.expression))
        for number, question in enumerate(quiz.questions, start=1)
        if number in report.off_target
    )


def save_results(results: list[Result], folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "evaluation.json"
    path.write_text(json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8")
    return path
