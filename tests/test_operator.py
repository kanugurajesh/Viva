"""People can always stop agents, and only people can."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import World

from viva.client import HubClient, HubRefused, signed_message
from viva.hub.actions import ACTIONS, Action, perform
from viva.hub.gate import Refused
from viva.hub.jobs import Nothing
from viva.hub.store import Store, first_broken
from viva.identity import KeyPair


def refused(code):
    return pytest.raises(HubRefused, match=f"^{code}:")


def test_stopping_one_agent_leaves_the_others_running(world):
    author, checker = world.join("Quiz Author"), world.join("Checker")
    assert world.operator("stop", agent_id=author.keys.id).status_code == 200
    with refused("agent_stopped"):
        author.act("inbox")
    assert checker.act("inbox") == {"jobs": []}

    world.operator("resume", agent_id=author.keys.id)
    assert author.act("inbox") == {"jobs": []}


def test_stopped_agent_cannot_register_again(world):
    owner, author = KeyPair(), HubClient(world.http, KeyPair())
    author.register(world.profile(author.keys, owner))
    world.operator("stop", agent_id=author.keys.id)
    with refused("agent_stopped"):
        author.register(world.profile(author.keys, owner, version=2))


def test_nothing_gets_through_after_a_stop_while_many_agents_are_acting(monkeypatch, tmp_path):
    """Ten agents act at once on a real database file while a person presses stop."""
    store = Store(str(tmp_path / "hub.db"))
    world = World(store)
    clients = [world.join(f"Agent {number}") for number in range(10)]

    def work(net, agent, message, body):
        store.log("worked", agent.agent_id)
        return {}

    monkeypatch.setitem(ACTIONS, "work", Action(None, Nothing, work))

    def keep_working(client):
        for _ in range(200):
            try:
                perform(world.net, signed_message(client.keys, "work", {}))
            except Refused as refusal:
                return refusal.code
        return "never stopped"

    with ThreadPoolExecutor(10) as pool:
        results = [pool.submit(keep_working, client) for client in clients]
        while not any(event.kind == "worked" for event in store.events()):
            time.sleep(0.001)
        world.operator("stop")

    kinds = [event.kind for event in store.events()]
    assert {result.result() for result in results} == {"network_stopped"}
    assert "worked" not in kinds[kinds.index("stopped") :]
    assert first_broken(store.events()) is None


def test_stopping_the_network_stops_everyone_and_new_arrivals(world):
    author = world.join()
    world.operator("stop")
    with refused("network_stopped"):
        author.act("inbox")
    with refused("network_stopped"):
        world.join("Newcomer")
    world.operator("resume")
    assert author.act("inbox")


def test_agents_cannot_use_the_stop_button(world):
    author = world.join()
    body = {"agent_id": author.keys.id, "why": "rival"}
    assert world.http.post("/operator/stop", json=body).status_code == 403
    assert author.act("inbox")


def test_stopping_an_unknown_agent_is_reported(world):
    assert world.operator("stop", agent_id="id_missing").status_code == 404


def test_every_stop_is_recorded_with_its_reason(world):
    world.operator("stop", why="Looks wrong")
    event = world.last_event()
    assert (event.kind, event.actor, event.why) == ("stopped", "operator", "Looks wrong")


def test_a_stopped_agent_asking_for_work_does_not_flood_the_record(world):
    agent = world.join()
    world.operator("stop", agent_id=agent.keys.id)
    entries = len(world.store.events())
    with refused("agent_stopped"):
        agent.act("inbox")
    assert len(world.store.events()) == entries
    with refused("agent_stopped"):
        agent.act("request_exam", {"skill": "write_quiz"})
    assert world.last_event().kind == "refused"
