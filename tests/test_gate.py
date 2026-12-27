"""Every way past the gate that an agent should not have."""

import pytest

from viva.client import HubClient, HubRefused, signed_message
from viva.hub.gate import MAX_AGE_MS
from viva.hub.store import now_ms
from viva.identity import KeyPair
from viva.models import Permission, Skill


def refused(code):
    return pytest.raises(HubRefused, match=f"^{code}:")


def test_a_registered_agent_can_act(world):
    author = world.join("Quiz Author")
    assert author.act("inbox") == {"jobs": []}


def test_unregistered_agent_is_refused(world):
    with refused("unknown_agent"):
        HubClient(world.http, KeyPair()).act("inbox")


def test_forged_sender_is_refused_and_the_forger_is_named(world):
    victim, mallory = world.join("Quiz Author"), world.join("Mallory")
    with refused("forged_sender"):
        mallory.send(signed_message(mallory.keys, "inbox", {}, sender=victim.keys.id))
    assert world.last_event().actor == mallory.keys.id


def test_using_the_victims_public_key_fails_and_blames_nobody(world):
    victim, mallory = world.join("Quiz Author"), world.join("Mallory")
    forged = signed_message(
        mallory.keys, "inbox", {}, sender=victim.keys.id, public_key=victim.keys.public_key
    )
    with refused("bad_signature"):
        mallory.send(forged)
    assert world.last_event().actor is None


def test_message_changed_in_transit_is_refused(world):
    author = world.join()
    message = signed_message(author.keys, "inbox", {"amount": 1})
    with refused("bad_signature"):
        author.send(message.model_copy(update={"body": {"amount": 999}}))


def test_replayed_message_is_refused_without_blaming_its_author(world):
    author = world.join()
    message = signed_message(author.keys, "inbox", {})
    author.send(message)
    with refused("replayed"):
        author.send(message)
    assert world.last_event().actor is None


@pytest.mark.parametrize("offset", [-MAX_AGE_MS - 5_000, MAX_AGE_MS + 5_000])
def test_messages_from_the_wrong_time_are_refused(world, offset):
    author = world.join()
    with refused("expired"):
        author.send(signed_message(author.keys, "inbox", {}, sent_at=now_ms() + offset))


def test_message_for_another_network_is_refused(world):
    author = world.join()
    with refused("wrong_recipient"):
        author.send(signed_message(author.keys, "inbox", {}, recipient="other-hub"))


def test_action_without_permission_is_refused(world):
    search = {"skill": Skill.WRITE_QUIZ}
    with refused("not_permitted"):
        world.join("Quiz Author").act("find_partner", search)
    allowed = world.join("Diagnoser", permissions=[Permission.HIRE_AGENTS])
    assert allowed.act("find_partner", search)["candidates"]


def test_unknown_action_is_refused(world):
    with refused("unknown_action"):
        world.join().act("give_review")
