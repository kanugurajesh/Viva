"""An independent check of the hub's record. It trusts signatures, not the hub.

Given the event log, it confirms that nothing was edited, that every receipt is backed by
messages the right agents signed, and that quizzes were judged correctly.
"""

from viva.hub.store import Event, first_broken, to_receipt
from viva.identity import id_of, verify
from viva.models import Message, Quiz, Skill
from viva.referee import quiz_faults
from viva.trust import Receipt, ReceiptKind


def audit(events: list[Event], last_seen: str | None = None) -> list[str]:
    """Every problem found. An empty list means the record holds up.

    `last_seen` is the newest hash from an earlier audit. Hash chains cannot show that the
    newest entries were removed, unless someone remembers how the log used to end.
    """
    broken = first_broken(events)
    if broken is not None:
        return [f"The log was changed at entry {broken}"]
    if last_seen and last_seen not in {event.hash for event in events}:
        return ["Entries seen in an earlier check are now missing"]
    problems = []
    teachers: set[str] = set()
    for event in events:
        if event.kind == "teacher_approved":
            teachers.add(event.data["target"])
        if event.kind == "receipt":
            problem = _receipt_problem(event, teachers)
            if problem:
                problems.append(f"Entry {event.seq}: {problem}")
    return problems


def _receipt_problem(event: Event, teachers: set[str]) -> str | None:
    receipt = to_receipt(event.data["receipt"])
    messages = [Message.model_validate(message) for message in event.data["evidence"]]
    if not all(verify(m.public_key, "message", m.signed_part(), m.signature) for m in messages):
        return "a signature in the evidence is not valid"
    if receipt.kind is ReceiptKind.MISCONDUCT:
        guilty = messages and id_of(messages[0].public_key) == receipt.worker
        return None if guilty else "the evidence does not name this agent"
    if any(id_of(m.public_key) != m.sender for m in messages):
        return "a message in the evidence has a forged sender"
    if receipt.requester_is_teacher and receipt.requester not in teachers:
        return "the requester was never approved as a teacher"

    delivery = next(
        (
            m
            for m in messages
            if m.action == "deliver"
            and m.sender == receipt.worker
            and m.body["job_id"] == receipt.receipt_id
        ),
        None,
    )
    if delivery is None:
        return "the worker never signed this delivery"
    if receipt.kind is ReceiptKind.JOB and receipt.passed:
        accepted = any(
            m.action == "accept_work"
            and m.body == {"job_id": event.data["task_id"], "accepted": True}
            for m in messages
        )
        if not accepted:
            return "nobody signed to accept this work"
    return _judgement_problem(receipt, delivery, event.data["brief"])


def _judgement_problem(receipt: Receipt, delivery: Message, brief: dict) -> str | None:
    """Quizzes can be marked again from the evidence alone."""
    if receipt.skill is not Skill.WRITE_QUIZ:
        return None
    faults = quiz_faults(Quiz.model_validate(delivery.body["output"]), brief["misconception"])
    if receipt.passed and faults:
        return "this quiz passed but has faults: " + "; ".join(faults)
    if not receipt.passed and not faults:
        return "this quiz failed but has no faults"
    return None
