"""The audit must catch a dishonest hub, even one that rebuilds the hash chain."""

import copy
from dataclasses import replace

import pytest
from scripted import Cast, do_job, spoil

from viva.audit import audit
from viva.hub.store import FIRST_HASH
from viva.models import Skill


@pytest.fixture
def events(world):
    """A full history: exams, one failed quiz, then a finished task."""
    cast = Cast(world)
    task, mistake = cast.start_task()
    bad = cast.hire_author(task, mistake)
    do_job(cast.author, bad, change=spoil)
    do_job(cast.checker, cast.hire_checker(task, bad))
    second = cast.agent("Second Author", Skill.WRITE_QUIZ)  # the first may not try again
    good = cast.hire_author(task, mistake, second)
    do_job(second, good)
    do_job(cast.checker, cast.hire_checker(task, good))
    cast.finish(task, mistake, good)
    return world.store.events()


def rewrite(events, choose, change):
    """Act as a dishonest hub: alter one entry, then recompute every hash after it."""
    result, previous, done = [], FIRST_HASH, False
    for event in events:
        data = copy.deepcopy(event.data)
        if not done and event.kind == "receipt" and choose(data["receipt"]):
            change(data)
            done = True
        event = replace(event, data=data, previous_hash=previous)
        event = replace(event, hash=event.digest())
        previous = event.hash
        result.append(event)
    assert done
    return result


def test_an_honest_history_passes(events):
    assert audit(events) == []


def test_edited_log_is_caught(events):
    events[3] = replace(events[3], why="something nicer")
    assert audit(events) == ["The log was changed at entry 4"]


def test_removing_the_newest_entries_is_caught_by_the_next_audit(events):
    assert audit(events[:-1]) == [], "a shorter chain looks fine on its own"
    assert audit(events, last_seen=events[-3].hash) == []
    assert "missing" in audit(events[:-1], last_seen=events[-1].hash)[0]


@pytest.mark.parametrize(
    ("choose", "change", "expected"),
    [
        (
            lambda r: not r["passed"],
            lambda data: data["receipt"].update(passed=True),
            "nobody signed to accept",
        ),
        (
            lambda r: r["passed"] and r["skill"] == "write_quiz",
            lambda data: data["receipt"].update(passed=False),
            "failed but has no faults",
        ),
        (
            lambda r: r["passed"],
            lambda data: data["receipt"].update(worker="id_someone_else"),
            "never signed this delivery",
        ),
        (
            lambda r: r["passed"],
            lambda data: data["evidence"][0]["body"].update(output={}),
            "signature in the evidence is not valid",
        ),
        (
            lambda r: r["kind"] == "job" and r["requester_is_teacher"],
            lambda data: data["receipt"].update(requester="id_fake_teacher"),
            "never approved as a teacher",
        ),
    ],
)
def test_a_dishonest_hub_is_caught(events, choose, change, expected):
    problems = audit(rewrite(events, choose, change))
    assert problems and expected in problems[0]
