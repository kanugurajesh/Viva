"""Command line entry point."""

import argparse
import sys

from dotenv import load_dotenv

from viva.agents.brain import BrainError, make_brain
from viva.models import Quiz

CHECK_PROMPT = (
    "Write 3 short questions for 10-year-olds who add fractions by adding the denominators. "
    "Use addition of two fractions with the same denominator."
)


def check_model() -> int:
    """Ask the model for one small quiz, to prove the connection works."""
    brain = make_brain()
    print(f"Mode: {brain.mode}")
    quiz = brain.ask("check", CHECK_PROMPT, Quiz)
    print(quiz.title)
    for question in quiz.questions:
        print(f"  {question.text}  [{question.expression} = {question.answer}]")
    return 0


def main() -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="viva", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-model", help="test the AI model connection")
    parser.parse_args()
    try:
        return check_model()
    except BrainError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
