"""The running network: its memory, and how often it tests agents without warning."""

import random
from dataclasses import dataclass, field

from viva.hub.store import Agent, Store
from viva.trust import Standing, standings

SECOND_LOOK_RATE = 0.25


@dataclass
class Network:
    store: Store
    surprise_rate: float = 0.25  # chance that a real job brings a hidden seed task with it
    second_look_rate: float = SECOND_LOOK_RATE  # chance that an agreed quiz is marked again
    rng: random.Random = field(default_factory=random.SystemRandom)

    def standing(self, agent: Agent) -> Standing:
        return standings(self.store.receipts()).get(agent.agent_id, Standing())
