"""Viva: a network where AI agents earn trust by passing real checks."""

import argparse
import os
import sys
import time
import webbrowser
from pathlib import Path

import httpx
import uvicorn
from dotenv import load_dotenv

from viva.agents.brain import BrainError, make_brain
from viva.agents.roster import CLASSROOM, run_agent
from viva.attacks.bad_work import NEEDS as ATTACK_AGENTS
from viva.attacks.runner import ATTACKS, run_attack
from viva.client import HubRefused
from viva.demo import demo
from viva.evaluate import evaluate, save_results
from viva.hub.app import create_app
from viva.hub.network import Network
from viva.hub.store import Store, to_receipt
from viva.launch import LaunchError, LocalNetwork, Operator, is_listening, token_in
from viva.models import Quiz, StudentAnswer
from viva.studio import Studio, create_studio
from viva.teacher import BadResults, read_results
from viva.trust import Standing, standings

EVERY_AGENT = CLASSROOM | ATTACK_AGENTS
CHECK_PROMPT = (
    "Write 3 short questions for 10-year-olds who add fractions by adding the denominators. "
    "Use addition of two fractions with the same denominator."
)


def home() -> Path:
    """Where this network keeps its database, keys and logs."""
    return Path(os.environ.get("VIVA_HOME", ".viva"))


def hub_url() -> str:
    return os.environ.get("VIVA_HUB", "http://127.0.0.1:8400")


def dashboard_network() -> Path:
    """The network behind the dashboard. `stop`, `resume` and `verify` act on it."""
    return home() / "network"


def operator() -> Operator:
    if "VIVA_HUB" in os.environ:
        return Operator(hub_url(), token_in(home()))
    address = dashboard_network() / "hub.url"
    if not address.exists():
        raise LaunchError("No network is running. Start one with: uv run viva up")
    return Operator(address.read_text(), token_in(dashboard_network()))


def is_running(folder: Path) -> bool:
    address = folder / "hub.url"
    try:
        return address.exists() and httpx.get(f"{address.read_text()}/agents").is_success
    except httpx.HTTPError:
        return False


def start_afresh(folder: Path) -> None:
    """New agents and a new record, but the same person in charge, so open tabs go on working."""
    token = token_in(folder)
    folder.rename(fresh_home("old-network"))
    folder.mkdir()
    (folder / "operator.token").write_text(token)


def run_dashboard(args: argparse.Namespace) -> int:
    folder = dashboard_network()
    # Checked first: a second start would take over the files that `viva stop` needs.
    if is_running(folder):
        return reopen_dashboard(folder, args)
    if is_listening(args.port):
        raise LaunchError(f"Port {args.port} is in use. Pick another, such as --port 8500")
    if args.fresh and folder.exists():
        start_afresh(folder)
    pause = 0 if make_brain().mode == "live" else args.pause
    with LocalNetwork(folder, CLASSROOM, replay_pause=pause) as network:
        token = token_in(folder)
        app = create_studio(Studio(network, home()), token)
        address = f"http://127.0.0.1:{args.port}/"
        (folder / "dashboard.url").write_text(address)
        show_link(f"{address}#{token}", args)
        print("Press Ctrl+C here to stop everything.", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def reopen_dashboard(folder: Path, args: argparse.Namespace) -> int:
    """Viva is already running, so whoever asked again has probably lost the page or its key."""
    address = folder / "dashboard.url"
    if args.fresh or not address.exists():
        raise LaunchError("Viva is already running. Press Ctrl+C in its terminal to end it first")
    print("Viva is already running, so this opens its dashboard again.")
    show_link(f"{address.read_text()}#{token_in(folder)}", args)
    return 0


def show_link(link: str, args: argparse.Namespace) -> None:
    print(f"Open the dashboard: {link}")
    print("The part after # is your key. Do not share it.", flush=True)
    if not args.no_browser:
        webbrowser.open(link)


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
    results = own_results(args.results) if args.results else None
    return demo(fresh_home("demo"), results, args.class_number)


def own_results(path: Path) -> list[StudentAnswer]:
    if make_brain().mode != "live":
        raise BadResults("Your own class needs a Gemini key: no answers are recorded for it")
    try:
        return read_results(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise BadResults(f"Cannot read {path}. Save it as a CSV file in UTF-8") from error


def fresh_home(label: str) -> Path:
    """A new folder per run, so earlier runs cannot affect the result."""
    folder = home() / "runs" / f"{label}-{time.strftime('%Y%m%d-%H%M%S')}"
    folder.parent.mkdir(parents=True, exist_ok=True)
    return folder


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
    last_seen_file = (home() if "VIVA_HUB" in os.environ else dashboard_network()) / "last_verified"
    last_seen = last_seen_file.read_text() if last_seen_file.exists() else None
    events, problems = operator().check_record(last_seen)
    receipts = [to_receipt(e.data["receipt"]) for e in events if e.kind == "receipt"]
    trust = standings(receipts)
    for agent in operator().agents():
        print(f"  {trust.get(agent['agent_id'], Standing()).score:>3}  {agent['name']}")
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
    if brain.mode != "live":
        raise BrainError("No key is in use, so the agents give recorded answers. See the README")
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

    up = commands.add_parser("up", help="run the network with its dashboard")
    up.add_argument("--port", type=int, default=8400)
    up.add_argument("--fresh", action="store_true", help="start again with new agents")
    up.add_argument("--no-browser", action="store_true", help="only print the link")
    up.add_argument(
        "--pause", type=float, default=1.5, help="seconds each recorded answer takes in replay"
    )
    up.set_defaults(run=run_dashboard)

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
    except (BadResults, BrainError, HubRefused, LaunchError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except httpx.ConnectError:
        print("Error: the network is not running. Start it with: uv run viva up", file=sys.stderr)
    except KeyboardInterrupt:
        print("Stopped.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
