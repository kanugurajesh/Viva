"""Who hired whom, and which of those jobs gave trust. The dashboard draws this as a map."""

from collections.abc import Iterable
from typing import Any

from viva.hub.store import Event, to_receipt
from viva.trust import ReceiptKind, credits


def connections(events: list[Event], agents: list[dict[str, Any]]) -> dict[str, Any]:
    """Everyone on the map, and one link for each pair where one hired the other.

    Agents who left stay on the map only if they worked here.

    `steps` is how many trusted links lie between an agent and a teacher, or None if no chain of
    trusted links reaches it. Fakes who only praise each other are always None.
    """
    links: dict[tuple[str, str], dict[str, Any]] = {}

    def link(hirer: str, worker: str) -> dict[str, Any]:
        empty = {"from": hirer, "to": worker, "jobs": 0, "trusted": 0, "failed": 0}
        return links.setdefault((hirer, worker), empty)

    for event in events:
        if event.kind == "hired":
            link(event.actor, event.data["worker"])["jobs"] += 1
    receipts = [to_receipt(event.data["receipt"]) for event in events if event.kind == "receipt"]
    for receipt, worth in credits(receipts):
        if receipt.kind is ReceiptKind.JOB:
            found = link(receipt.requester, receipt.worker)
            found["trusted"] += worth > 0
            found["failed"] += not receipt.passed

    teachers = [agent["agent_id"] for agent in agents if agent["is_teacher"]]
    steps = _steps_from(teachers, [pair for pair, found in links.items() if found["trusted"]])
    worked = {agent_id for pair in links for agent_id in pair}
    people = [
        {
            "id": agent["agent_id"],
            "name": agent["name"],
            "score": agent["score"],
            "is_teacher": agent["is_teacher"],
            "steps": steps.get(agent["agent_id"]),
        }
        for agent in agents
        if not agent["revoked"] or agent["agent_id"] in worked
    ]
    return {"people": people, "links": list(links.values())}


def _steps_from(start: Iterable[str], trusted: list[tuple[str, str]]) -> dict[str, int]:
    """Walk outwards along trusted links, one step at a time."""
    steps = dict.fromkeys(start, 0)
    edge = list(steps)
    while edge:
        reached = {to for hirer, to in trusted if hirer in edge and to not in steps}
        steps |= dict.fromkeys(reached, steps[edge[0]] + 1)
        edge = list(reached)
    return steps
