import pytest

from viva.client import HubClient, HubRefused
from viva.identity import KeyPair
from viva.models import Permission


def refused(code):
    return pytest.raises(HubRefused, match=f"^{code}:")


@pytest.mark.parametrize("copy", ["Quiz Author", "quiz-author", "QuizAuth0r", "Qu1z Author"])
def test_lookalike_names_are_refused(world, copy):
    world.join("Quiz Author")
    with refused("name_taken"):
        world.join(copy)


def test_agent_cannot_give_itself_permissions(world):
    client = HubClient(world.http, KeyPair())
    signed = world.profile(client.keys)
    signed.profile.permissions.append(Permission.READ_CLASS_RESULTS)
    with refused("altered_profile"):
        client.register(signed)


def test_agent_cannot_register_someone_elses_profile(world):
    victims_profile = world.profile(KeyPair())
    with refused("not_your_profile"):
        HubClient(world.http, KeyPair()).register(victims_profile)


def test_profile_updates_need_the_same_owner_and_a_newer_version(world):
    owner, client = KeyPair(), HubClient(world.http, KeyPair())
    client.register(world.profile(client.keys, owner, version=2))
    with refused("old_profile"):
        client.register(world.profile(client.keys, owner, version=1))
    with refused("owner_changed"):
        client.register(world.profile(client.keys, KeyPair(), version=3))
    client.register(world.profile(client.keys, owner, version=3, description="Updated"))
    assert world.store.agent(client.keys.id).profile.description == "Updated"


def test_registering_twice_is_harmless(world):
    client = HubClient(world.http, KeyPair())
    profile = world.profile(client.keys)
    client.register(profile)
    assert client.register(profile)["status"] == "already registered"


def test_keys_survive_a_restart(tmp_path):
    path = tmp_path / "agent.key"
    assert KeyPair.load_or_create(path).id == KeyPair.load_or_create(path).id
