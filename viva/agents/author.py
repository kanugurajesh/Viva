"""Writes a quiz that targets one mistake."""

from typing import Any

from viva.agents.worker import CannotDo, Worker
from viva.models import Quiz, QuizBrief, Skill
from viva.referee import WRONG_METHODS, layout_problems

MAX_DRAFTS = 3

PROMPT = """You write fraction practice for 10 to 12 year olds.

This class makes one particular mistake: {mistake}.

Write {count} questions that a student making this mistake would get WRONG, so that practising
them fixes the mistake. Make them different from each other, easier ones first.

Rules:
- Each question is one calculation with two fractions, using the sign {operator}.
- The question text must show the calculation exactly once, written exactly like the
  expression, for example "3/4 {operator} 1/8". A short everyday story around it is welcome.
- Do not mention any other fraction in the text, and do not give hints.
- Use only positive fractions with bottoms from 2 to 12. No mixed numbers.
- Work out each answer carefully, in lowest terms, for example "5/6" or "2".
"""


class Author(Worker):
    skill = Skill.WRITE_QUIZ

    def work(self, job: dict[str, Any]) -> tuple[Quiz, str]:
        brief = QuizBrief.model_validate(job["brief"])
        prompt = self.first_prompt(brief)
        for _ in range(MAX_DRAFTS):
            quiz = self.brain.ask("author", prompt, Quiz)
            problems = layout_problems(quiz, brief.question_count)
            if not problems:
                mistake = WRONG_METHODS[brief.misconception].description
                return quiz, f"Each question exposes the class's mistake: {mistake}"
            prompt = (
                f"{self.first_prompt(brief)}\nYour last draft broke these rules, so avoid them:\n"
                + "\n".join(f"- {problem}" for problem in problems)
            )
        raise CannotDo("My drafts kept breaking the layout rules")

    @staticmethod
    def first_prompt(brief: QuizBrief) -> str:
        method = WRONG_METHODS[brief.misconception]
        return PROMPT.format(
            mistake=method.description, operator=method.operator, count=brief.question_count
        )
