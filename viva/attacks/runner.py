"""Runs an attack on a fresh network of its own, so results never depend on earlier runs."""

from collections.abc import Callable
from pathlib import Path

from viva.agents.roster import Member
from viva.attacks import bad_work, fake_reviews, impersonation
from viva.attacks.common import Report
from viva.audit import audit
from viva.demo import wait_for_team
from viva.launch import LocalNetwork

ATTACKS: dict[str, tuple[dict[str, Member], Callable[..., Report]]] = {
    "impersonation": (impersonation.NEEDS, impersonation.run),
    "fake-reviews": (fake_reviews.NEEDS, fake_reviews.run),
    "bad-work": (bad_work.NEEDS, bad_work.run),
}


def run_attack(name: str, home: Path, **options: int) -> Report:
    members, attack = ATTACKS[name]
    # Hidden seeds are off here only so that every run gives the same numbers.
    with LocalNetwork(home, members, surprise_rate=0) as network:
        wait_for_team(network)
        report = attack(network, **options)
        problems = audit(network.operator.events())
        report.notes.append("Record check: " + ("; ".join(problems) or "sound"))
        return report
