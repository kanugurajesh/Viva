"""The trust map must tell the truth about who is linked to a teacher."""

from viva.attacks.runner import run_attack
from viva.connections import connections
from viva.hub.store import Event
from viva.trust import Receipt, ReceiptKind

PEOPLE = {"teacher": True, "lead": False, "author": False, "fake1": False, "fake2": False}


def agents():
    return [
        {
            "agent_id": name,
            "name": name.title(),
            "score": 0,
            "is_teacher": is_teacher,
            "revoked": False,
        }
        for name, is_teacher in PEOPLE.items()
    ]


def history(*jobs):
    """Events for some jobs, each given as (who hired, whom, did the work pass)."""
    events = []
    for number, (hirer, worker, passed) in enumerate(jobs):
        receipt = Receipt(
            receipt_id=f"job{number}",
            kind=ReceiptKind.JOB,
            worker=worker,
            worker_owner=f"{worker}-owner",
            passed=passed,
            requester=hirer,
            requester_owner=f"{hirer}-owner",
            requester_is_teacher=PEOPLE[hirer],
        )
        events.append(event("hired", hirer, {"job_id": f"job{number}", "worker": worker}))
        events.append(event("receipt", hirer, {"receipt": receipt.__dict__}))
    return events


def event(kind, actor, data):
    return Event(seq=0, at=0, actor=actor, kind=kind, why="", data=data, previous_hash="")


def drawn(events):
    found = connections(events, agents())
    steps = {person["id"]: person["steps"] for person in found["people"]}
    return steps, {(link["from"], link["to"]): link for link in found["links"]}


def test_steps_count_trusted_links_from_a_teacher():
    steps, links = drawn(history(("teacher", "lead", True), ("lead", "author", True)))
    assert steps == {"teacher": 0, "lead": 1, "author": 2, "fake1": None, "fake2": None}
    assert links["teacher", "lead"]["trusted"] == links["lead", "author"]["trusted"] == 1


def test_fakes_who_praise_each_other_are_joined_to_nobody():
    ring = [("fake1", "fake2", True), ("fake2", "fake1", True)] * 3
    steps, links = drawn(history(*ring))
    assert steps["fake1"] is steps["fake2"] is None
    assert [(link["jobs"], link["trusted"]) for link in links.values()] == [(3, 0), (3, 0)]


def test_agents_who_left_stay_on_the_map_only_if_they_worked():
    everyone = [agent | {"revoked": agent["agent_id"] in ("lead", "fake1")} for agent in agents()]
    found = connections(history(("teacher", "lead", True)), everyone)
    assert {person["id"] for person in found["people"]} == {"teacher", "lead", "author", "fake2"}


def test_bad_work_makes_no_trusted_link():
    steps, links = drawn(history(("teacher", "lead", False)))
    assert steps["lead"] is None
    assert (links["teacher", "lead"]["trusted"], links["teacher", "lead"]["failed"]) == (0, 1)


def test_a_real_fake_review_attack_never_reaches_the_teacher(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVA_MODE", "replay")
    found = run_attack("fake-reviews", tmp_path, accounts=5).connections
    attackers = [p for p in found["people"] if p["name"].startswith(("Mallory", "Happy"))]
    assert len(attackers) == 6
    assert all(person["steps"] is None for person in attackers)
    mallory = next(p["id"] for p in attackers if p["name"] == "Mallory")
    praise = [link for link in found["links"] if link["to"] == mallory]
    assert (len(praise), sum(link["jobs"] for link in praise)) == (5, 10)
    assert sum(link["trusted"] for link in found["links"]) == 0
