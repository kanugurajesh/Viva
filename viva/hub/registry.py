"""Joining the network, and leaving it when a key is stolen."""

from pydantic import ValidationError

from viva.hub.gate import Refused
from viva.hub.jobs import cancel_jobs_of
from viva.hub.network import Network
from viva.identity import id_of, verify
from viva.models import Message, Profile, SignedProfile

LOOKALIKES = str.maketrans({"0": "o", "1": "l", "i": "l", " ": None, "-": None})


def name_key(name: str) -> str:
    """Names that look alike share a key, so 'Quiz-Auth0r' cannot sit beside 'Quiz Author'."""
    return name.lower().translate(LOOKALIKES)


def register(net: Network, message: Message) -> dict:
    """Add an agent, or update its profile. The gate has already checked the message."""
    store = net.store
    try:
        signed = SignedProfile.model_validate(message.body)
    except ValidationError as error:
        raise Refused("bad_profile", f"The profile has {error.error_count()} problems") from error

    profile = signed.profile
    if id_of(profile.public_key) != message.sender:
        raise Refused(
            "not_your_profile", "This profile belongs to another agent", culprit=message.sender
        )
    contents = profile.model_dump(mode="json")
    if not verify(profile.owner_key, "profile", contents, signed.owner_signature):
        raise Refused(
            "altered_profile", "The owner did not sign this profile", culprit=message.sender
        )

    key = name_key(profile.name)
    holder = store.agent(store.name_holder(key) or "")
    if holder and holder.agent_id != message.sender:
        if not (holder.revoked and holder.owner == profile.owner_key):
            raise Refused(
                "name_taken", f"The name '{profile.name}' is too close to an existing agent"
            )
        store.release_name(holder.agent_id)

    current = store.agent(message.sender)
    if current and current.profile.owner_key != profile.owner_key:
        raise Refused("owner_changed", "An agent cannot move to a different owner")
    if _owner_name_is_taken(net, profile):
        raise Refused(
            "owner_name_taken", f"The owner '{profile.owner_name}' is known by a different key"
        )
    if current and profile.version <= current.profile.version:
        if profile == current.profile:
            return {"agent_id": message.sender, "status": "already registered"}
        raise Refused("old_profile", "A newer version of this profile is already registered")

    store.save_agent(message.sender, key, signed)
    store.log(
        "registered",
        message.sender,
        message.why,
        name=profile.name,
        owner=profile.owner_name,
        signed_profile=signed.model_dump(mode="json"),
    )
    return {"agent_id": message.sender, "status": "updated" if current else "registered"}


def _owner_name_is_taken(net: Network, profile: Profile) -> bool:
    """An owner may have many agents, but nobody else may borrow its good name."""
    wanted = name_key(profile.owner_name)
    return any(
        name_key(agent.profile.owner_name) == wanted and agent.owner != profile.owner_key
        for agent in net.store.agents()
    )


def revoke(net: Network, message: Message) -> dict:
    """An owner permanently shuts out a key, for example one that was stolen.

    Only the owner can sign this, so the thief cannot. It works even while the network is
    stopped. The owner may then register a new key under the same name, starting from zero.
    """
    agent = net.store.agent(str(message.body.get("agent_id")))
    if agent is None or id_of(agent.owner) != message.sender:
        raise Refused("not_your_agent", "Only an agent's owner can revoke it")
    if not agent.revoked:
        net.store.revoke_agent(agent.agent_id)
        net.store.log("revoked", agent.agent_id, message.why, owner=agent.profile.owner_name)
        cancel_jobs_of(net, agent.agent_id, "Its owner revoked its key")
    return {"agent_id": agent.agent_id, "status": "revoked"}
