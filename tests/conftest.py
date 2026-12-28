import pytest
from fastapi.testclient import TestClient

from viva.client import HubClient, signed_profile
from viva.hub.app import create_app
from viva.hub.network import Network
from viva.hub.store import Store
from viva.identity import KeyPair
from viva.models import Permission, Skill

OPERATOR = {"X-Operator-Token": "test-token"}


class World:
    """A hub in memory, plus helpers to add agents to it."""

    def __init__(self, store: Store | None = None):
        self.store = store or Store()
        self.net = Network(self.store, surprise_rate=0, second_look_rate=0)
        self.http = TestClient(create_app(self.net, operator_token="test-token"))

    def profile(self, keys, owner=None, name="Quiz Author", **changes):
        fields = {
            "name": name,
            "owner_name": f"{name} Owner",
            "description": "Test agent",
            "skills": [Skill.WRITE_QUIZ],
            "permissions": [Permission.DO_JOBS],
        } | changes
        return signed_profile(keys, owner or KeyPair(), **fields)

    def join(self, name="Quiz Author", **changes) -> HubClient:
        client = HubClient(self.http, KeyPair())
        client.register(self.profile(client.keys, name=name, **changes))
        return client

    def operator(self, command, **body):
        return self.http.post(f"/operator/{command}", json={"why": "test"} | body, headers=OPERATOR)

    def last_event(self):
        return self.store.events()[-1]


@pytest.fixture
def world():
    world = World()
    with world.http:  # one event loop for the whole test, which is much faster
        yield world
