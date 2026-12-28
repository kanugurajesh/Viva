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


@pytest.mark.parametrize("copy", ["Northside Quiz Lab", "northside quiz-lab", "N0rthside Quiz Lab"])
def test_nobody_can_borrow_another_owners_name(world, copy):
    owner = KeyPair()
    world.join("Quiz Author", owner=owner, owner_name="Northside Quiz Lab")
    with refused("owner_name_taken"):
        world.join("Stranger", owner_name=copy)
    world.join("Second Agent", owner=owner, owner_name="Northside Quiz Lab")


def test_an_agent_cannot_rename_its_owner_to_a_trusted_one(world):
    world.join("Quiz Author", owner_name="Northside Quiz Lab")
    owner, client = KeyPair(), HubClient(world.http, KeyPair())
    client.register(world.profile(client.keys, owner, name="Stranger"))
    renamed = world.profile(
        client.keys, owner, name="Stranger", owner_name="Northside Quiz Lab", version=2
    )
    with refused("owner_name_taken"):
        client.register(renamed)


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


@pytest.fixture
def owned(world):
    owner = HubClient(world.http, KeyPair())
    agent = HubClient(world.http, KeyPair())
    agent.register(world.profile(agent.keys, owner.keys))
    return owner, agent


def test_only_the_owner_can_revoke_a_key(world, owned):
    owner, agent = owned
    body = {"agent_id": agent.keys.id}
    for outsider in (agent, world.join("Mallory")):
        with refused("not_your_agent"):
            outsider.act("revoke", body)
    owner.act("revoke", body, "The key was stolen")
    with refused("key_revoked"):
        agent.act("inbox")
    with refused("key_revoked"):
        agent.register(world.profile(agent.keys, owner.keys, version=2))


def test_only_the_same_owner_can_reuse_a_revoked_agents_name(world, owned):
    owner, agent = owned
    owner.act("revoke", {"agent_id": agent.keys.id})
    with refused("name_taken"):
        world.join("Quiz Author")
    replacement = HubClient(world.http, KeyPair())
    assert replacement.register(world.profile(replacement.keys, owner.keys))
    assert replacement.act("inbox") == {"jobs": []}


def test_a_key_can_be_revoked_while_the_network_is_stopped(world, owned):
    owner, agent = owned
    world.operator("stop")
    assert owner.act("revoke", {"agent_id": agent.keys.id})["status"] == "revoked"
