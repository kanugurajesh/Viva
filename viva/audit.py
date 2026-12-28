"""An independent check of the hub's record. It trusts signatures, not the hub.

Given the event log, it confirms that nothing was edited, that every receipt is backed by
messages the right agents signed, that quizzes were judged correctly, and that the scores on
show are the ones the receipts lead to.
"""

from dataclasses import dataclass, field
from typing import Any

from viva.hub.store import Event, first_broken, to_receipt
from viva.identity import id_of, verify
from viva.models import Message, Quiz, SignedProfile, Skill
from viva.referee import quiz_faults
from viva.trust import Receipt, ReceiptKind, Standing, standings


@dataclass
class Known:
    """What earlier entries have proved."""

    teachers: set[str] = field(default_factory=set)
    owners: dict[str, str] = field(default_factory=dict)
    hires: dict[str, dict[str, Any] | None] = field(default_factory=dict)  # by job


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
    if any(e.kind == "registered" and "signed_profile" not in e.data for e in events):
        return [
            "An older version of Viva made this record. Start again with: uv run viva up --fresh"
        ]
    problems = []
    known = Known()
    for event in events:
        if event.kind == "teacher_approved":
            known.teachers.add(event.data["target"])
        if event.kind == "hired":
            known.hires[event.data["job_id"]] = event.data.get("message")
        if event.kind == "registered":
            signed = SignedProfile.model_validate(event.data["signed_profile"])
            profile = signed.profile
            contents = profile.model_dump(mode="json")
            if verify(profile.owner_key, "profile", contents, signed.owner_signature):
                known.owners[id_of(profile.public_key)] = profile.owner_key
            else:
                problems.append(f"Entry {event.seq}: the owner did not sign this profile")
        if event.kind == "receipt":
            problem = _receipt_problem(event, known)
            if problem:
                problems.append(f"Entry {event.seq}: {problem}")
    return problems


def score_problems(events: list[Event], agents: list[dict[str, Any]]) -> list[str]:
    """Work every score out again from the receipts, and compare it with the one on show."""
    trust = standings(to_receipt(e.data["receipt"]) for e in events if e.kind == "receipt")
    problems = []
    for agent in agents:
        score = trust.get(agent["agent_id"], Standing()).score
        if score != agent["score"]:
            problems.append(f"{agent['name']} is shown as {agent['score']}, not {score}")
    return problems


def _receipt_problem(event: Event, known: Known) -> str | None:
    receipt = to_receipt(event.data["receipt"])
    messages = [Message.model_validate(message) for message in event.data["evidence"]]
    if not all(verify(m.public_key, "message", m.signed_part(), m.signature) for m in messages):
        return "a signature in the evidence is not valid"
    if receipt.kind is ReceiptKind.MISCONDUCT:
        guilty = messages and id_of(messages[0].public_key) == receipt.worker
        return None if guilty else "the evidence does not name this agent"
    if any(id_of(m.public_key) != m.sender for m in messages):
        return "a message in the evidence has a forged sender"
    if receipt.requester_is_teacher and receipt.requester not in known.teachers:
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
    if receipt.worker_owner != known.owners.get(receipt.worker) or (
        receipt.requester and receipt.requester_owner != known.owners.get(receipt.requester)
    ):
        return "it names the wrong owner"
    if receipt.kind is ReceiptKind.JOB and receipt.passed:
        task = event.data["task_id"]
        accepted_by = {
            m.sender
            for m in messages
            if m.action == "accept_work" and m.body == {"job_id": task, "accepted": True}
        }
        if not accepted_by:
            return "nobody signed to accept this work"
        if receipt.receipt_id == task:
            if receipt.requester not in accepted_by:
                return "it was accepted by somebody other than the requester"
        elif not _signed_hire(receipt, task, known):
            return "the requester never signed this hire"
    return _judgement_problem(receipt, delivery, event.data["brief"])


def _signed_hire(receipt: Receipt, task: str, known: Known) -> bool:
    """Did the agent named as the requester really hire this worker for this task?"""
    evidence = known.hires.get(receipt.receipt_id)
    if evidence is None:
        return False
    m = Message.model_validate(evidence)
    return (
        verify(m.public_key, "message", m.signed_part(), m.signature)
        and id_of(m.public_key) == m.sender == receipt.requester
        and m.action == "hire"
        and (m.body["worker"], m.body["skill"], m.body["task_id"])
        == (receipt.worker, receipt.skill, task)
    )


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
