"""The one door into the network. Every agent action passes these checks, in this order."""

from dataclasses import dataclass

from viva.hub.store import Agent, Store
from viva.identity import id_of, verify
from viva.models import HUB, Message, Permission

MAX_AGE_MS = 60_000


@dataclass
class Refused(Exception):
    """The hub said no.

    `culprit` is set only when a signature proves who misbehaved. Without proof nobody is
    blamed, or attackers could damage an honest agent's reputation by pretending to be it.
    """

    code: str
    reason: str
    culprit: str | None = None


def check_identity(store: Store, message: Message) -> None:
    """Is this message really from its sender, meant for us, and new?"""
    if not verify(message.public_key, "message", message.signed_part(), message.signature):
        raise Refused("bad_signature", "The signature does not match the message")

    signer = id_of(message.public_key)
    if signer != message.sender:
        raise Refused(
            "forged_sender",
            "The signature belongs to a different agent than the one named as the sender",
            culprit=signer,
        )
    if message.recipient != HUB:
        raise Refused("wrong_recipient", "This message was meant for someone else")

    oldest = store.clock() - MAX_AGE_MS
    if not oldest <= message.sent_at <= store.clock() + MAX_AGE_MS:
        raise Refused("expired", "The message is too old or dated in the future")
    if not store.use_nonce(message.sender, message.nonce, message.sent_at, forget_before=oldest):
        raise Refused("replayed", "This exact message was already used")


def check_running(store: Store, sender: str) -> Agent | None:
    """Has a person stopped this agent or the network? Returns the agent if it is registered."""
    if store.network_stopped():
        raise Refused("network_stopped", "A person has stopped the whole network")
    agent = store.agent(sender)
    if agent and agent.revoked:
        raise Refused("key_revoked", "This agent's owner revoked its key")
    if agent and agent.stopped:
        raise Refused("agent_stopped", "A person has stopped this agent")
    return agent


def check_allowed(agent: Agent | None, needs: Permission | None) -> Agent:
    """Is this agent registered, and did its owner permit this?"""
    if agent is None:
        raise Refused("unknown_agent", "Register before acting")
    if needs is not None and needs not in agent.profile.permissions:
        raise Refused("not_permitted", f"This agent's owner did not allow '{needs}'")
    return agent
