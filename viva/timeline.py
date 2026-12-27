"""Turns log entries into sentences a person can follow."""

from collections.abc import Mapping

from viva.hub.store import Event

WORK = {
    "diagnose_class": "find the class's main mistake",
    "write_quiz": "write a quiz",
    "check_quiz": "check a quiz",
}


def mark(event: Event) -> str | None:
    """A tick or a cross for the margin, when something was judged."""
    if event.kind == "receipt":
        return "tick" if event.data["receipt"]["passed"] else "cross"
    if event.kind == "checked":
        return "tick" if event.data["passed"] else "cross"
    return {"refused": "cross", "completed": "tick", "disputed": "cross"}.get(event.kind)


def describe(event: Event, names: Mapping[str, str]) -> str:
    """What happened, without the reason. `names` maps agent IDs to names."""
    data = event.data
    actor = names.get(event.actor or "", event.actor or "Someone unknown")
    work = WORK.get(data.get("skill", ""), "do a job")
    match event.kind:
        case "registered":
            return f"{data['name']} joined, owned by {data['owner']}"
        case "teacher_approved":
            return f"{names.get(data['target'], 'An account')} was approved as a teacher"
        case "tested":
            kind = "an exam" if data["test"] == "exam" else "a hidden test"
            return f"{names.get(data['worker'], 'An agent')} was given {kind}: {work}"
        case "searched":
            return f"{actor} searched for an agent to {work}"
        case "hired":
            return f"{actor} hired {names.get(data['worker'], 'an agent')} to {work}"
        case "accepted":
            return f"{actor} accepted a job to {work}"
        case "read_results":
            return f"{actor} read the class results"
        case "delivered":
            return f"{actor} handed in work: {work}"
        case "checked":
            return "The quiz passed its check" if data["passed"] else "The quiz failed its check"
        case "receipt":
            outcome = "gained credit" if data["receipt"]["passed"] else "lost trust"
            return f"{actor} {outcome}"
        case "completed":
            return f"{actor} accepted the finished task"
        case "disputed":
            return f"{actor} rejected the finished task"
        case "cancelled":
            return f"{'The operator' if actor == 'operator' else actor} cancelled a job"
        case "revoked":
            return f"{data['owner']} revoked the key of {actor}"
        case "stopped" | "resumed":
            target = names.get(data["target"], "the whole network")
            return f"The operator {event.kind} {target}"
        case "refused":
            claimed = names.get(data["claimed_sender"], "an unknown account")
            blame = f", and {actor} was caught" if event.actor else ""
            return f"Refused '{data['action']}' sent as {claimed}{blame}"
        case _:
            return f"{actor}: {event.kind}"
