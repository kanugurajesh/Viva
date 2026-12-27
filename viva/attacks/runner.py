"""Runs an attack on a fresh network of its own, so results never depend on earlier runs."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from viva.agents.roster import Member
from viva.attacks import bad_work, fake_reviews, impersonation, lab
from viva.attacks.common import Report
from viva.audit import audit
from viva.launch import LocalNetwork

ATTACKS: dict[str, tuple[dict[str, Member], Callable[..., Report]]] = {
    "impersonation": (impersonation.NEEDS, impersonation.run),
    "fake-reviews": (fake_reviews.NEEDS, fake_reviews.run),
    "bad-work": (bad_work.NEEDS, bad_work.run),
}
# Designed by a visitor in the dashboard
LAB: dict[str, tuple[dict[str, Member], Callable[..., Report]]] = {
    "your-quiz": (lab.YOUR_QUIZ_NEEDS, lab.your_quiz),
    "your-message": (lab.YOUR_MESSAGE_NEEDS, lab.your_message),
}


def run_attack(name: str, home: Path, **options: Any) -> Report:
    members, attack = (ATTACKS | LAB)[name]
    # Hidden seeds are off here only so that every run gives the same numbers.
    with LocalNetwork(home, members, surprise_rate=0) as network:
        network.wait_until_ready()
        report = attack(network, **options)
        problems = audit(network.operator.events())
        report.notes.append("Record check: " + ("; ".join(problems) or "sound"))
        return report
