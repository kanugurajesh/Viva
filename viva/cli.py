"""Viva: a network where AI agents earn trust by passing real checks."""

import argparse
import os
import sys
import time
from pathlib import Path

import httpx
import uvicorn
from dotenv import load_dotenv

from viva.agents.brain import BrainError, make_brain
from viva.agents.roster import run_agent
from viva.attacks.bad_work import NEEDS as EVERY_AGENT
from viva.attacks.runner import ATTACKS, run_attack
from viva.audit import audit
from viva.client import HubRefused
from viva.demo import demo, read_results
from viva.evaluate import evaluate, save_results
from viva.hub.app import create_app
from viva.hub.network import Network
from viva.hub.store import Store, to_receipt
from viva.launch import LaunchError, Operator, token_in
from viva.models import Quiz
from viva.trust import Standing, standings

CHECK_PROMPT = (
    "Write 3 short questions for 10-year-olds who add fractions by adding the denominators. "
    "Use addition of two fractions with the same denominator."
)


def home() -> Path:
    """Where this network keeps its database, keys and logs."""
    return Path(os.environ.get("VIVA_HOME", ".viva"))


def hub_url() -> str:
    return os.environ.get("VIVA_HUB", "http://127.0.0.1:8400")


def operator() -> Operator:
    return Operator(hub_url(), token_in(home()))


def run_hub(args: argparse.Namespace) -> int:
    token = token_in(home())
    rate = float(os.environ.get("VIVA_SURPRISE_RATE", "0.25"))
    network = Network(Store(str(home() / "hub.db")), surprise_rate=rate)
    url = httpx.URL(hub_url())
    uvicorn.run(create_app(network, token), host=url.host, port=url.port or 80, log_level="info")
    return 0


def start_agent(args: argparse.Namespace) -> int:
    run_agent(args.role, EVERY_AGENT[args.role], hub_url(), home())
    return 0


def run_demo(args: argparse.Namespace) -> int:
    results = read_results(args.results) if args.results else None
    return demo(fresh_home("demo"), results, args.class_number)


def fresh_home(label: str) -> Path:
    """A new folder per run, so earlier runs cannot affect the result."""
    return home() / "runs" / f"{label}-{time.strftime('%Y%m%d-%H%M%S')}"


def attack(args: argparse.Namespace) -> int:
    names = list(ATTACKS) if args.name == "all" else [args.name]
    survived = True
    for name in names:
        options = {"accounts": args.accounts} if name == "fake-reviews" else {}
        print(f"Setting up a fresh network for '{name}'...", flush=True)
        report = run_attack(name, fresh_home(name), **options)
        report.show()
        print(f"  Saved to {report.save(home() / 'reports')}\n")
        survived = survived and report.survived
    return 0 if survived else 1


def run_evaluation(args: argparse.Namespace) -> int:
    results = evaluate(fresh_home("evaluate"))
    for result in results:
        print(result.line())
    print(f"\nSaved to {save_results(results, home() / 'reports')}")
    return 0


def control(args: argparse.Namespace) -> int:
    """Stop or resume one agent, or everything."""
    result = operator().command(args.command, args.agent_id, args.why)
    print(f"{result['target']}: {'stopped' if result['stopped'] else 'running'}")
    return 0


def verify_record(args: argparse.Namespace) -> int:
    """Check the hub's whole record independently, then show every score it leads to."""
    events = operator().events()
    last_seen_file = home() / "last_verified"
    last_seen = last_seen_file.read_text() if last_seen_file.exists() else None
    problems = audit(events, last_seen)
    receipts = [to_receipt(e.data["receipt"]) for e in events if e.kind == "receipt"]
    trust = standings(receipts)
    for agent in operator().agents():
        score = trust.get(agent["agent_id"], Standing()).score
        print(f"  {score:>3}  {agent['name']}")
        if score != agent["score"]:
            problems.append(f"{agent['name']} is shown as {agent['score']}, not {score}")
    for problem in problems:
        print(f"PROBLEM: {problem}", file=sys.stderr)
    if problems:
        return 1
    if events:
        last_seen_file.write_text(events[-1].hash)
    print(f"Record is sound: {len(events)} entries, {len(receipts)} receipts")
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


def record(args: argparse.Namespace) -> int:
    from viva.record import record_all  # loads the Gemini SDK, which nothing else here needs

    return record_all(redo=args.redo)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="viva", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    show = commands.add_parser("demo", help="three agents complete a teacher's task")
    show.add_argument("--class-number", type=int, default=0, help="which made-up class to use")
    show.add_argument("--results", type=Path, help="your own CSV: student, expression, answer")
    show.set_defaults(run=run_demo)

    attacks = commands.add_parser("attack", help="run one of the three attacks, or all")
    attacks.add_argument("name", choices=[*ATTACKS, "all"])
    attacks.add_argument(
        "--accounts",
        type=int,
        choices=range(2, 51),
        default=10,
        metavar="2-50",
        help="how many fake accounts to use in fake-reviews",
    )
    attacks.set_defaults(run=attack)

    evaluation = commands.add_parser("evaluate", help="measure results over many classes")
    evaluation.set_defaults(run=run_evaluation)

    hub = commands.add_parser("hub", help="run only the network hub")
    hub.set_defaults(run=run_hub)

    agent = commands.add_parser("agent", help="run one agent")
    agent.add_argument("role", choices=EVERY_AGENT)
    agent.set_defaults(run=start_agent)

    for name in ("stop", "resume"):
        command = commands.add_parser(name, help=f"{name} one agent, or the whole network")
        command.add_argument("agent_id", nargs="?", help="leave out for the whole network")
        command.add_argument("--why", default="Operator's decision", help="reason to record")
        command.set_defaults(run=control)

    verify = commands.add_parser("verify", help="check the record and rebuild every score")
    verify.set_defaults(run=verify_record)

    check = commands.add_parser("check-model", help="test the AI model connection")
    check.set_defaults(run=check_model)

    recorder = commands.add_parser("record", help="record real model answers for replay mode")
    recorder.add_argument("--redo", action="store_true", help="replace existing recordings")
    recorder.set_defaults(run=record)
    return parser


def main() -> int:
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")  # so × and ÷ survive being piped on Windows
    args = build_parser().parse_args()
    try:
        return args.run(args)
    except (BrainError, HubRefused, LaunchError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except httpx.ConnectError:
        print(f"Error: no hub is running at {hub_url()}. Start it: viva hub", file=sys.stderr)
    except KeyboardInterrupt:
        print("Stopped.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
