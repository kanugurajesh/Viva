"""What agents can do on the network, and the permission each action needs."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from viva.hub.gate import Refused, check_allowed, check_identity, check_running
from viva.hub.registry import register
from viva.hub.store import Agent, Store
from viva.models import Message, Permission

Handler = Callable[[Store, Agent, dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class Action:
    needs: Permission | None
    handler: Handler


def whoami(store: Store, agent: Agent, body: dict[str, Any]) -> dict[str, Any]:
    return {"agent_id": agent.agent_id, "name": agent.profile.name}


ACTIONS: dict[str, Action] = {
    "whoami": Action(needs=None, handler=whoami),
}


def perform(store: Store, message: Message) -> dict[str, Any]:
    """Check a message and carry it out. Refusals are recorded, then raised."""
    try:
        with store.transaction():
            check_identity(store, message)
            agent = check_running(store, message.sender)
            if message.action == "register":
                return register(store, message)
            action = ACTIONS.get(message.action)
            if action is None:
                raise Refused("unknown_action", f"There is no action called '{message.action}'")
            return action.handler(store, check_allowed(agent, action.needs), message.body)
    except Refused as refusal:
        _record_refusal(store, message, refusal)
        raise


def _record_refusal(store: Store, message: Message, refusal: Refused) -> None:
    known_culprit = refusal.culprit and store.agent(refusal.culprit)
    store.log(
        "refused",
        actor=refusal.culprit if known_culprit else None,
        why=refusal.reason,
        code=refusal.code,
        action=message.action,
        claimed_sender=message.sender,
    )
