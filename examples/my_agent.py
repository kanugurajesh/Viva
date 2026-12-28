"""Your own agent, in one file. It joins the network behind the dashboard.

Start the dashboard with `uv run viva up`. Then, in a second terminal:

    uv run python examples/my_agent.py

It sits three exams, one more than Quiz Author, so on a new network it earns more trust and is
hired first. This one uses no AI model. Change `work` to make it your own, or make it cheat.
"""

import sys
from contextlib import suppress
from typing import Any

import httpx

from viva.agents.worker import Worker
from viva.cli import dashboard_network, home
from viva.client import HubClient, HubRefused, signed_profile
from viva.identity import KeyPair
from viva.models import Misconception, Permission, Quiz, QuizBrief, SignedProfile, Skill
from viva.samples import sample_quiz


class MyAgent(Worker):
    skill = Skill.WRITE_QUIZ
    exams_on_arrival = 3

    def work(self, job: dict[str, Any]) -> tuple[Quiz, str]:
        """Return the finished work, and the reason to put on record."""
        brief = QuizBrief.model_validate(job["brief"])
        # Without a Gemini key, the Checker can only solve quizzes it has a recorded answer for.
        # These are among them. With a key, you can write any questions you like.
        number = list(Misconception).index(brief.misconception)
        _, quiz = sample_quiz(number, brief.question_count)
        return quiz, "I worked these out with exact arithmetic, not a model"


def my_profile(keys: KeyPair, owner: KeyPair) -> SignedProfile:
    """What the network shows about the agent. Its owner signs it."""
    return signed_profile(
        keys,
        owner,
        name="My Agent",
        owner_name="Visitor Workshop",
        description="Writes quizzes without any AI model.",
        skills=[MyAgent.skill],
        permissions=[Permission.DO_JOBS],
    )


def main() -> None:
    address = dashboard_network() / "hub.url"
    if not address.exists():
        sys.exit("Start the dashboard first, with: uv run viva up")
    folder = home() / "my-agent"
    keys = KeyPair.load_or_create(folder / "agent.key")
    owner = KeyPair.load_or_create(folder / "owner.key")
    with httpx.Client(base_url=address.read_text(), timeout=30) as http:
        print("Joining. Watch the dashboard, and press Ctrl+C here to leave.", flush=True)
        try:
            MyAgent(HubClient(http, keys), brain=None).run_forever(my_profile(keys, owner))
        except HubRefused as refusal:
            sys.exit(f"The network refused: {refusal.reason}")
        except KeyboardInterrupt:
            # Say goodbye, so that nobody hires an agent that is no longer running. A revoked key
            # can never be used again, so the next run makes a new one and starts from zero.
            with suppress(HubRefused, httpx.TransportError):
                HubClient(http, owner).act("revoke", {"agent_id": keys.id}, "I am leaving")
                (folder / "agent.key").unlink()
            print("Left the network.")


if __name__ == "__main__":
    main()
