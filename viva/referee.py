"""Settles arguments with exact arithmetic. No AI model is involved here.

A misconception is written as the wrong method a student follows. That lets code prove three
things: whether an answer is right, whether a question would expose the mistake, and which
mistake a class is really making.
"""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

from viva.models import Misconception, Quiz, StudentAnswer

FRACTION = r"\d{1,3}/\d{1,3}"
SUM_PATTERN = re.compile(rf"({FRACTION})\s*([+\-×÷])\s*({FRACTION})")
FRACTION_PATTERN = re.compile(rf"(?<![\d/]){FRACTION}(?![\d/])")
# What may stand next to a sum: words, punctuation, or a blank to fill in. Not a number, a sign or
# a bracket, because "2 1/4 + 2/4" and "1/4 + 2/4 × 3" are different sums from "1/4 + 2/4".
MARKS = r"[.,:;?!'\"“”‘’]"
BEFORE_SUM = re.compile(rf"(^|(?<!\d){MARKS}|{MARKS}\s+|(?<![A-Za-z])(?![xX]\s)[A-Za-z]+\s+)$")
AFTER_SUM = re.compile(rf"\s*($|{MARKS}(?!\d)|=[\s?_]*$)|\s+(?![xX]\b)[A-Za-z]")


class RefereeError(ValueError):
    """The text cannot be read as a fraction calculation."""


@dataclass(frozen=True)
class Sum:
    """Two fractions and an operator, kept exactly as written (2/4 is not turned into 1/2)."""

    top1: int
    bottom1: int
    operator: str
    top2: int
    bottom2: int

    @classmethod
    def parse(cls, text: str) -> "Sum":
        match = SUM_PATTERN.fullmatch(text.strip())
        if not match:
            raise RefereeError(f"'{text}' is not two fractions with + - × or ÷ between them")
        left, operator, right = match.groups()
        parsed = cls(*map(int, left.split("/")), operator, *map(int, right.split("/")))
        if 0 in (parsed.bottom1, parsed.bottom2) or (operator == "÷" and parsed.top2 == 0):
            raise RefereeError(f"'{text}' divides by zero")
        return parsed

    @classmethod
    def find(cls, text: str) -> "Sum":
        """The first sum shown in a question."""
        match = SUM_PATTERN.search(text)
        if not match:
            raise RefereeError(f"No sum found in '{text}'")
        return cls.parse(match.group())

    def __str__(self) -> str:
        return f"{self.top1}/{self.bottom1} {self.operator} {self.top2}/{self.bottom2}"

    def answer(self) -> Fraction:
        left, right = Fraction(self.top1, self.bottom1), Fraction(self.top2, self.bottom2)
        match self.operator:
            case "+":
                return left + right
            case "-":
                return left - right
            case "×":
                return left * right
            case _:
                return left / right


@dataclass(frozen=True)
class WrongMethod:
    description: str
    operator: str
    top: Callable[[Sum], int]
    bottom: Callable[[Sum], int]


WRONG_METHODS = {
    Misconception.ADDS_DENOMINATORS: WrongMethod(
        "Adds the tops and adds the bottoms, so 1/4 + 2/4 becomes 3/8",
        "+",
        lambda s: s.top1 + s.top2,
        lambda s: s.bottom1 + s.bottom2,
    ),
    Misconception.SKIPS_COMMON_DENOMINATOR: WrongMethod(
        "Adds the tops and keeps the larger bottom without converting, so 1/2 + 1/4 becomes 2/4",
        "+",
        lambda s: s.top1 + s.top2,
        lambda s: max(s.bottom1, s.bottom2),
    ),
    Misconception.KEEPS_DENOMINATOR_WHEN_MULTIPLYING: WrongMethod(
        "Multiplies the tops but keeps the first bottom, so 2/5 × 3/5 becomes 6/5",
        "×",
        lambda s: s.top1 * s.top2,
        lambda s: s.bottom1,
    ),
    Misconception.DIVIDES_WITHOUT_FLIPPING: WrongMethod(
        "Multiplies straight across instead of dividing, so 1/2 ÷ 3/4 becomes 3/8",
        "÷",
        lambda s: s.top1 * s.top2,
        lambda s: s.bottom1 * s.bottom2,
    ),
    Misconception.FLIPS_FIRST_FRACTION: WrongMethod(
        "Flips the first fraction instead of the second, so 1/2 ÷ 3/4 becomes 6/4",
        "÷",
        lambda s: s.bottom1 * s.top2,
        lambda s: s.top1 * s.bottom2,
    ),
}


def wrong_answer(mistake: Misconception, problem: Sum) -> Fraction | None:
    """What a student making this mistake would write, or None if it does not apply."""
    method = WRONG_METHODS[mistake]
    if problem.operator != method.operator or method.bottom(problem) == 0:
        return None
    return Fraction(method.top(problem), method.bottom(problem))


def exposes(mistake: Misconception, problem: Sum) -> bool:
    """Would a student making this mistake get this question wrong?"""
    wrong = wrong_answer(mistake, problem)
    return wrong is not None and wrong != problem.answer()


def read_answer(text: str) -> Fraction:
    """Read '3/4' or '2'. Equal values count as equal, so 2/4 and 1/2 match."""
    if not re.fullmatch(r"-?\d{1,6}(/\d{1,6})?", text.strip()):
        raise RefereeError(f"'{text}' is not a fraction")
    try:
        return Fraction(text.strip())
    except ZeroDivisionError:
        raise RefereeError(f"'{text}' divides by zero") from None


def layout_problems(quiz: Quiz, question_count: int) -> list[str]:
    """Reasons a quiz cannot be judged at all. This says nothing about whether it is right.

    The question must show exactly the sum the referee will check. Otherwise an author could
    ask students one thing, tell the referee another, and have an honest checker blamed.
    """
    problems = []
    if len(quiz.questions) != question_count:
        problems.append(f"Expected {question_count} questions, got {len(quiz.questions)}")
    seen = set()
    for number, question in enumerate(quiz.questions, start=1):
        try:
            problem = Sum.parse(question.expression)
            read_answer(question.answer)
        except RefereeError as error:
            problems.append(f"Question {number}: {error}")
            continue
        shown = {str(Sum.parse(match.group())) for match in SUM_PATTERN.finditer(question.text)}
        fractions = set(FRACTION_PATTERN.findall(question.text))
        expected = {f"{problem.top1}/{problem.bottom1}", f"{problem.top2}/{problem.bottom2}"}
        if shown != {str(problem)} or fractions != expected:
            problems.append(f"Question {number}: the text must show '{problem}' and no other sum")
        elif not all(
            BEFORE_SUM.search(question.text[: match.start()].lstrip())
            and AFTER_SUM.match(question.text[match.end() :])
            for match in SUM_PATTERN.finditer(question.text)
        ):
            problems.append(f"Question {number}: nothing may be joined on to '{problem}'")
        if problem in seen:
            problems.append(f"Question {number}: repeats an earlier sum")
        seen.add(problem)
    return problems


def quiz_faults(quiz: Quiz, mistake: Misconception) -> list[str]:
    """Proven faults: wrong answers, and questions the mistake would not get wrong."""
    faults = []
    for number, question in enumerate(quiz.questions, start=1):
        problem = Sum.parse(question.expression)
        if read_answer(question.answer) != problem.answer():
            faults.append(f"Question {number}: {problem} is {problem.answer()}")
        if not exposes(mistake, problem):
            faults.append(f"Question {number}: {problem} does not test the class's mistake")
    return faults


def count_mistakes(results: list[StudentAnswer]) -> Counter[Misconception]:
    """How many wrong answers each misconception explains exactly."""
    counts: Counter[Misconception] = Counter()
    for result in results:
        problem, given = Sum.parse(result.expression), read_answer(result.answer)
        if given != problem.answer():
            counts.update(m for m in Misconception if wrong_answer(m, problem) == given)
    return counts


def class_problem(results: list[StudentAnswer]) -> str | None:
    """Why nobody could diagnose this class, or None if there is a mistake to find."""
    try:
        found = count_mistakes(results)
    except RefereeError as error:
        return str(error)
    return None if found else "No wrong answer in these results fits a mistake that we know"


def is_main_mistake(mistake: Misconception, results: list[StudentAnswer]) -> bool:
    counts = count_mistakes(results)
    return bool(counts) and counts[mistake] == max(counts.values())
