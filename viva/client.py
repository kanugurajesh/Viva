"""How an agent talks to the hub. Agents and attackers use this same public API."""

import secrets
from typing import Any

import httpx

from viva.hub.store import now_ms
from viva.identity import KeyPair
from viva.models import HUB, Message, Permission, Profile, SignedProfile, Skill


class HubRefused(Exception):
    def __init__(self, code: str, reason: str):
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


def signed_message(
    keys: KeyPair, action: str, body: dict[str, Any], why: str = "", **changes: Any
) -> Message:
    """Build and sign a message. `changes` override fields first, which attack tests rely on."""
    fields = {
        "sender": keys.id,
        "public_key": keys.public_key,
        "recipient": HUB,
        "action": action,
        "body": body,
        "why": why,
        "sent_at": now_ms(),
        "nonce": secrets.token_hex(16),
    } | changes
    return Message(**fields, signature=keys.sign("message", fields))


def signed_profile(
    agent: KeyPair,
    owner: KeyPair,
    *,
    name: str,
    owner_name: str,
    description: str,
    skills: list[Skill],
    permissions: list[Permission],
    version: int = 1,
) -> SignedProfile:
    """The owner states what the agent is and what it may do, and signs it."""
    profile = Profile(
        public_key=agent.public_key,
        name=name,
        description=description,
        skills=skills,
        permissions=permissions,
        owner_name=owner_name,
        owner_key=owner.public_key,
        version=version,
    )
    signature = owner.sign("profile", profile.model_dump(mode="json"))
    return SignedProfile(profile=profile, owner_signature=signature)


class HubClient:
    def __init__(self, http: httpx.Client, keys: KeyPair):
        self.http = http
        self.keys = keys

    def act(self, action: str, body: dict[str, Any] | None = None, why: str = "") -> dict[str, Any]:
        return self.send(signed_message(self.keys, action, body or {}, why))

    def send(self, message: Message) -> dict[str, Any]:
        response = self.http.post("/act", json=message.model_dump(mode="json"))
        if response.status_code == 403:
            raise HubRefused(**response.json())
        response.raise_for_status()
        return response.json()

    def my_score(self) -> int:
        """This agent's own trust, from the public list."""
        agents = self.http.get("/agents").raise_for_status().json()
        return next(agent["score"] for agent in agents if agent["agent_id"] == self.keys.id)

    def register(self, profile: SignedProfile, why: str = "Joining the network") -> dict[str, Any]:
        return self.act("register", profile.model_dump(mode="json"), why)
