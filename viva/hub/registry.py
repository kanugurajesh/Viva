"""Joining the network."""

from pydantic import ValidationError

from viva.hub.gate import Refused
from viva.hub.network import Network
from viva.identity import id_of, verify
from viva.models import Message, SignedProfile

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
    if store.name_holder(key) not in (None, message.sender):
        raise Refused("name_taken", f"The name '{profile.name}' is too close to an existing agent")

    current = store.agent(message.sender)
    if current and current.profile.owner_key != profile.owner_key:
        raise Refused("owner_changed", "An agent cannot move to a different owner")
    if current and profile.version <= current.profile.version:
        if profile == current.profile:
            return {"agent_id": message.sender, "status": "already registered"}
        raise Refused("old_profile", "A newer version of this profile is already registered")

    store.save_agent(message.sender, key, signed)
    store.log(
        "registered", message.sender, message.why, name=profile.name, owner=profile.owner_name
    )
    return {"agent_id": message.sender, "status": "registered"}
