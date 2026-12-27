"""Made-up quizzes and class results. No real students. The same number gives the same sample."""

import random
from fractions import Fraction

from viva.models import Misconception, Question, Quiz, StudentAnswer
from viva.referee import WRONG_METHODS, Sum, exposes, wrong_answer

WORDINGS = [
    "Work out {sum}.",
    "What is {sum}? Give your answer in its simplest form.",
    "Calculate {sum} and show your steps.",
    "Mia says she can do {sum} in her head. What should she get?",
]


def make_sums(mistake: Misconception, count: int, rng: random.Random) -> list[Sum]:
    """Different sums that this mistake gets wrong."""
    sums: list[Sum] = []
    while len(sums) < count:
        bottom1, bottom2 = rng.randint(2, 9), rng.randint(2, 9)
        if mistake is Misconception.ADDS_DENOMINATORS and rng.random() < 0.5:
            bottom2 = bottom1
        problem = Sum(
            rng.randint(1, bottom1 - 1),
            bottom1,
            WRONG_METHODS[mistake].operator,
            rng.randint(1, bottom2 - 1),
            bottom2,
        )
        if problem not in sums and exposes(mistake, problem):
            sums.append(problem)
    return sums


def sample_quiz(number: int, question_count: int = 5) -> tuple[Misconception, Quiz]:
    rng = random.Random(f"quiz-{number}")
    mistake = list(Misconception)[number % len(Misconception)]
    questions = [
        Question(
            text=rng.choice(WORDINGS).format(sum=problem),
            expression=str(problem),
            answer=str(problem.answer()),
        )
        for problem in make_sums(mistake, question_count, rng)
    ]
    return mistake, Quiz(title=f"Fractions practice {number + 1}", questions=questions)


def sample_class(
    number: int, students: int = 12, questions: int = 6
) -> tuple[Misconception, list[StudentAnswer]]:
    """A class where about half the answers follow one mistake, with some random slips."""
    rng = random.Random(f"class-{number}")
    mistake = list(Misconception)[number % len(Misconception)]
    sums = make_sums(mistake, questions, rng)
    results = []
    for student in range(1, students + 1):
        makes_mistake = rng.random() < 0.6
        for problem in sums:
            given = problem.answer()
            if makes_mistake and rng.random() < 0.85:
                given = wrong_answer(mistake, problem) or given
            elif rng.random() < 0.08:
                given += Fraction(1, problem.bottom1)
            results.append(
                StudentAnswer(
                    student=f"Student {student:02}", expression=str(problem), answer=str(given)
                )
            )
    return mistake, results
