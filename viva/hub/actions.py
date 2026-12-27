"""What agents can do on the network, and the permission each action needs."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from viva.hub import jobs
from viva.hub.gate import Refused, check_allowed, check_identity, check_running
from viva.hub.network import Network
from viva.hub.registry import register, revoke
from viva.hub.store import Agent
from viva.models import Message, Permission
from viva.trust import Receipt, ReceiptKind


@dataclass(frozen=True)
class Action:
    needs: Permission | None
    body: type[BaseModel]
    handler: Callable[[Network, Agent, Message, Any], dict[str, Any]]
    only_looks: bool = False


ACTIONS: dict[str, Action] = {
    "find_partner": Action(Permission.HIRE_AGENTS, jobs.PartnerSearch, jobs.find_partner),
    "hire": Action(Permission.HIRE_AGENTS, jobs.HireRequest, jobs.hire),
    "job_status": Action(Permission.HIRE_AGENTS, jobs.JobRequest, jobs.job_status, only_looks=True),
    "cancel": Action(Permission.HIRE_AGENTS, jobs.JobRequest, jobs.cancel),
    "accept_work": Action(Permission.HIRE_AGENTS, jobs.Verdict, jobs.accept_work),
    "request_exam": Action(Permission.DO_JOBS, jobs.ExamRequest, jobs.request_exam),
    "inbox": Action(Permission.DO_JOBS, jobs.Nothing, jobs.inbox, only_looks=True),
    "accept": Action(Permission.DO_JOBS, jobs.JobRequest, jobs.accept),
    "deliver": Action(Permission.DO_JOBS, jobs.Delivery, jobs.deliver),
    "give_up": Action(Permission.DO_JOBS, jobs.JobRequest, jobs.give_up),
    "read_class_results": Action(
        Permission.READ_CLASS_RESULTS, jobs.JobRequest, jobs.read_class_results
    ),
}

# Refusals that a signature proves were deliberate cheating.
CHEATING = {"forged_sender", "not_your_profile", "altered_profile"}
STOPPED = {"agent_stopped", "network_stopped"}


def perform(net: Network, message: Message) -> dict[str, Any]:
    """Check a message and carry it out. Refusals are recorded, then raised."""
    try:
        with net.store.transaction():
            check_identity(net.store, message)
            if message.action == "revoke":
                return revoke(net, message)
            agent = check_running(net.store, message.sender)
            if message.action == "register":
                return register(net, message)
            action = ACTIONS.get(message.action)
            if action is None:
                raise Refused("unknown_action", f"There is no action called '{message.action}'")
            agent = check_allowed(agent, action.needs)
            return action.handler(net, agent, message, _read_body(action, message))
    except Refused as refusal:
        _record_refusal(net, message, refusal)
        raise


def _read_body(action: Action, message: Message) -> BaseModel:
    try:
        return action.body.model_validate(message.body)
    except ValidationError as error:
        first = error.errors()[0]
        place = ".".join(map(str, first["loc"]))
        raise Refused("bad_request", f"{place}: {first['msg']}"[:400]) from error


def _record_refusal(net: Network, message: Message, refusal: Refused) -> None:
    action = ACTIONS.get(message.action)
    if refusal.code in STOPPED and action and action.only_looks:
        return  # stopped agents keep asking whether they may go on, which would flood the record
    culprit = net.store.agent(refusal.culprit) if refusal.culprit else None
    with net.store.transaction():
        net.store.log(
            "refused",
            actor=culprit.agent_id if culprit else None,
            why=refusal.reason,
            code=refusal.code,
            action=message.action,
            claimed_sender=message.sender,
        )
        if culprit and refusal.code in CHEATING:
            receipt = Receipt(
                receipt_id=f"misconduct_{message.nonce}",
                kind=ReceiptKind.MISCONDUCT,
                worker=culprit.agent_id,
                worker_owner=culprit.owner,
                passed=False,
            )
            net.store.add_receipt(receipt, refusal.reason, [message.model_dump(mode="json")])
