"""The audit must catch a dishonest hub, even one that rebuilds the hash chain."""

import copy
from dataclasses import replace

import pytest
from scripted import Cast, do_job, spoil

from viva.audit import audit, score_problems
from viva.hub.store import FIRST_HASH
from viva.models import Skill
from viva.samples import sample_class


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


def test_a_colleagues_praise_cannot_be_recorded_as_a_teachers(world, events):
    """A teacher's praise is worth more, and this teacher did accept the task."""

    def lie(data):
        teacher = world.store.agent(data["evidence"][1]["sender"])
        assert teacher.is_teacher
        data["receipt"].update(
            requester=teacher.agent_id, requester_owner=teacher.owner, requester_is_teacher=True
        )

    def by_colleague(r):
        return r["kind"] == "job" and r["passed"] and not r["requester_is_teacher"]

    assert "never signed this hire" in audit(rewrite(events, by_colleague, lie))[0]


def test_praise_from_a_fake_cannot_be_recorded_as_a_teachers(world):
    cast = Cast(world)
    fakes = [
        cast.agent(name, Skill.DIAGNOSE_CLASS, ["hire_agents", "read_class_results", "do_jobs"])
        for name in ("Fake Boss", "Fake Worker")
    ]
    honest_teacher = cast.teacher
    brief = {"goal": "x", "wants_quiz": False}
    rows = [row.model_dump() for row in sample_class(0)[1]]
    body = {"worker": fakes[1].keys.id, "skill": Skill.DIAGNOSE_CLASS, "brief": brief}
    task = fakes[0].act("hire", body | {"student_results": rows})["task_id"]
    do_job(fakes[1], task)
    fakes[0].act("accept_work", {"job_id": task, "accepted": True})
    teacher = world.store.agent(honest_teacher.keys.id)
    lie = {
        "requester": teacher.agent_id,
        "requester_owner": teacher.owner,
        "requester_is_teacher": True,
    }
    forged = rewrite(
        world.store.events(),
        lambda r: r["kind"] == "job",
        lambda data: data["receipt"].update(lie),
    )
    assert "accepted by somebody other than the requester" in audit(forged)[0]


def test_a_score_that_does_not_match_its_receipts_is_caught(world, events):
    agents = world.http.get("/agents").json()
    assert score_problems(events, agents) == []
    agents[1]["score"] = 99
    assert "is shown as 99, not" in score_problems(events, agents)[0]


def test_class_results_never_enter_the_record(world, events):
    assert "Student 01" not in str(events)


def test_a_record_from_an_older_version_is_explained(events):
    old = [
        replace(e, data={k: v for k, v in e.data.items() if k != "signed_profile"}) for e in events
    ]
    previous, rebuilt = FIRST_HASH, []
    for event in old:
        event = replace(event, previous_hash=previous)
        event = replace(event, hash=event.digest())
        previous = event.hash
        rebuilt.append(event)
    assert "older version" in audit(rebuilt)[0]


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
        (
            lambda r: r["kind"] == "job" and r["passed"] and r["requester_is_teacher"],
            lambda data: data["evidence"].pop(1),
            "nobody signed to accept",
        ),
        (
            lambda r: r["passed"],
            lambda data: data["receipt"].update(worker_owner="0" * 64),
            "names the wrong owner",
        ),
    ],
)
def test_a_dishonest_hub_is_caught(events, choose, change, expected):
    problems = audit(rewrite(events, choose, change))
    assert problems and expected in problems[0]
