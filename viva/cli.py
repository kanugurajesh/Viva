"""Viva: a network where AI agents earn trust by passing real checks."""

import argparse
import os
import secrets
import sys
from pathlib import Path

import httpx
import uvicorn
from dotenv import load_dotenv

from viva.agents.brain import BrainError, make_brain
from viva.hub.app import create_app
from viva.hub.store import Store
from viva.models import Quiz

DATA_DIR = Path(".viva")
TOKEN_FILE = DATA_DIR / "operator.token"
CHECK_PROMPT = (
    "Write 3 short questions for 10-year-olds who add fractions by adding the denominators. "
    "Use addition of two fractions with the same denominator."
)


def hub_url() -> str:
    return os.environ.get("VIVA_HUB", "http://127.0.0.1:8400")


def operator_token() -> str:
    """The secret that proves a command comes from the person in charge."""
    if not TOKEN_FILE.exists():
        DATA_DIR.mkdir(exist_ok=True)
        TOKEN_FILE.write_text(secrets.token_urlsafe(24))
    return TOKEN_FILE.read_text().strip()


def run_hub(args: argparse.Namespace) -> int:
    token = operator_token()
    app = create_app(Store(str(DATA_DIR / "hub.db")), token)
    url = httpx.URL(hub_url())
    uvicorn.run(app, host=url.host, port=url.port or 80, log_level="warning")
    return 0


def control(args: argparse.Namespace) -> int:
    """Stop or resume one agent, or everything."""
    response = httpx.post(
        f"{hub_url()}/operator/{args.command}",
        json={"agent_id": args.agent_id, "why": args.why},
        headers={"X-Operator-Token": operator_token()},
    )
    if response.is_error:
        print(f"Error: {response.json()['detail']}", file=sys.stderr)
        return 1
    result = response.json()
    print(f"{result['target']}: {'stopped' if result['stopped'] else 'running'}")
    return 0


def check_model(args: argparse.Namespace) -> int:
    """Ask the model for one small quiz, to prove the connection works."""
    brain = make_brain()
    print(f"Mode: {brain.mode}")
    quiz = brain.ask("check", CHECK_PROMPT, Quiz)
    print(quiz.title)
    for question in quiz.questions:
        print(f"  {question.text}  [{question.expression} = {question.answer}]")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="viva", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    hub = commands.add_parser("hub", help="run the network hub")
    hub.set_defaults(run=run_hub)

    for name in ("stop", "resume"):
        command = commands.add_parser(name, help=f"{name} one agent, or the whole network")
        command.add_argument("agent_id", nargs="?", help="leave out for the whole network")
        command.add_argument("--why", default="Operator's decision", help="reason to record")
        command.set_defaults(run=control)

    check = commands.add_parser("check-model", help="test the AI model connection")
    check.set_defaults(run=check_model)
    return parser


def main() -> int:
    load_dotenv()
    args = build_parser().parse_args()
    try:
        return args.run(args)
    except BrainError as error:
        print(f"Error: {error}", file=sys.stderr)
    except httpx.ConnectError:
        print(f"Error: no hub is running at {hub_url()}. Start it: viva hub", file=sys.stderr)
    return 1
