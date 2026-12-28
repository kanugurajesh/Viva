"""The example agent in the README must keep working as the network changes."""

import runpy
from pathlib import Path

import pytest

from viva.client import HubClient
from viva.identity import KeyPair
from viva.models import Misconception, QuizBrief, Skill
from viva.referee import quiz_faults

EXAMPLE = Path(__file__).parent.parent / "examples" / "my_agent.py"


@pytest.fixture
def example():
    return runpy.run_path(str(EXAMPLE))


def test_it_passes_its_exams_and_outranks_quiz_author(world, example):
    client = HubClient(world.http, KeyPair())
    agent = example["MyAgent"](client, brain=None)
    agent.join(example["my_profile"](client.keys, KeyPair()))
    for _ in range(8):
        agent.take_turn()
    assert client.my_score() == 47, "three exams, against 43 for Quiz Author's two"
    assert agent.exams_finished == 3


def test_running_it_again_after_a_change_keeps_its_trust(world, example, monkeypatch):
    client, owner = HubClient(world.http, KeyPair()), KeyPair()
    for run in range(2):
        monkeypatch.setattr("time.time", lambda run=run: 1_800_000_000 + run)
        agent = example["MyAgent"](client, brain=None)
        agent.join(example["my_profile"](client.keys, owner))
        for _ in range(8):
            agent.take_turn()
        assert client.my_score() == 47
    assert agent.exams_finished == 0, "it already proved itself"


@pytest.mark.parametrize("mistake", Misconception)
def test_its_quizzes_are_right(example, mistake):
    agent = example["MyAgent"](client=None, brain=None)
    brief = QuizBrief(misconception=mistake)
    quiz, why = agent.work({"brief": brief.model_dump(mode="json")})
    assert quiz_faults(quiz, mistake) == [] and why
    assert agent.skill is Skill.WRITE_QUIZ


def test_it_says_what_to_do_when_the_dashboard_is_not_running(tmp_path, monkeypatch, example):
    monkeypatch.setenv("VIVA_HOME", str(tmp_path))
    with pytest.raises(SystemExit, match="uv run viva up"):
        example["main"]()
