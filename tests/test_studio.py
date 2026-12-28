"""The dashboard's server, driving a real network with recorded model answers."""

import re
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from viva.agents.roster import CLASSROOM
from viva.hub.store import Event, JobStatus
from viva.launch import LocalNetwork
from viva.models import Skill
from viva.studio import Studio, _team_ready, create_studio

TOKEN = "a-secret-for-the-test"
PROTECTED = [
    ("GET", "/api/state"),
    ("GET", "/api/timeline"),
    ("GET", "/api/trust/anyone"),
    ("GET", "/api/record"),
    ("GET", "/api/classes"),
    ("GET", "/api/attacks"),
    ("POST", "/api/stop"),
    ("POST", "/api/resume"),
    ("POST", "/api/task"),
    ("POST", "/api/task/decision"),
    ("POST", "/api/task/cancel"),
    ("POST", "/api/attacks"),
    ("POST", "/api/attacks/your-quiz"),
    ("POST", "/api/attacks/your-message"),
]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("studio")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("VIVA_MODE", "replay")
        with LocalNetwork(home / "network", CLASSROOM, surprise_rate=0) as network:
            yield create_studio(Studio(network, home), TOKEN)


@pytest.fixture(scope="module")
def page(app):
    with TestClient(app, headers={"X-Viva-Token": TOKEN}) as client:
        wait_for(lambda: state(client)["team_ready"])
        yield client


def state(page):
    return page.get("/api/state").json()


def wait_for(ready, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := ready():
            return found
        time.sleep(0.2)
    raise AssertionError("This took too long")


def test_no_task_can_start_until_every_part_has_a_proven_agent():
    team = [{"skills": [skill], "score": 33} for skill in Skill]
    assert _team_ready(team)
    team[1]["score"] = 0  # still sitting its first exam
    assert not _team_ready(team)


def attack(page, path, body):
    assert page.post(f"/api/attacks{path}", json=body).status_code == 202
    wait_for(lambda: not state(page)["attack"]["running"])
    assert state(page)["attack"]["problem"] is None
    return page.get("/api/attacks").json()["reports"]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_nothing_works_without_the_secret_link(app, method, path):
    with TestClient(app) as stranger:
        assert stranger.request(method, path, json={}).status_code == 403


def test_the_list_above_covers_every_route(app):
    routes = {(m, r.path) for r in app.routes for m in getattr(r, "methods", None) or []}
    api = {(m, p.replace("{agent_id}", "anyone")) for m, p in routes if p.startswith("/api")}
    assert api == set(PROTECTED)


def test_the_page_may_only_run_its_own_code(page):
    response = page.get("/")
    assert response.status_code == 200
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


def test_every_link_in_the_page_leads_somewhere(page):
    html = page.get("/").text
    pages = set(re.findall(r'id="page-(\w+)"', html))
    assert pages == {"home", "classroom", "lab", "guide"}
    assert set(re.findall(r'href="#(\w+)"', html)) == pages


def test_a_teacher_can_get_and_accept_a_quiz(page):
    assert page.post("/api/task", json={"class_number": 0}).status_code == 200
    assert page.post("/api/task", json={"class_number": 1}).status_code == 409

    def delivered():
        task = state(page)["task"]
        return task if task["status"] == "delivered" else None

    task = wait_for(delivered)
    assert len(task["quiz"]["questions"]) == 5
    hired = [e for e in page.get("/api/timeline").json() if e["kind"] == "hired"]
    author = next(e["worker"] for e in hired if e["skill"] == "write_quiz")
    assert author in {a["agent_id"] for a in state(page)["agents"]}, "the page offers to stop it"
    before = {a["name"]: a["score"] for a in state(page)["agents"]}
    assert page.post("/api/task/decision", json={"accepted": True}).status_code == 200
    after = {a["name"]: a["score"] for a in state(page)["agents"]}
    assert after["Diagnoser"] > before["Diagnoser"]
    assert after["Instant Quizzes"] == 0
    assert page.get("/api/record").json()["problems"] == []


def test_a_teacher_can_cancel_a_task_and_ask_again(page):
    assert page.post("/api/task/cancel").status_code == 409, "the last task is over"
    before = {a["name"]: a["score"] for a in state(page)["agents"]}
    page.post("/api/task", json={"class_number": 3})
    assert page.post("/api/task/cancel").status_code == 200
    after = state(page)
    assert after["task"]["status"] == "cancelled"
    assert "You cancelled this task" in after["task"]["ended_because"]
    assert {a["name"]: a["score"] for a in after["agents"]} == before


def test_a_person_can_stop_and_resume_the_network(page):
    page.post("/api/stop", json={})
    stopped = state(page)
    assert stopped["network_stopped"]
    assert page.post("/api/task", json={"class_number": 1}).status_code == 409
    page.post("/api/resume", json={})
    assert not state(page)["network_stopped"]


def test_a_visitor_can_hand_in_a_bad_quiz(page):
    quiz = page.get("/api/attacks").json()["quiz"]
    answers = [question["answer"] for question in quiz["questions"]]
    report = attack(page, "/your-quiz", {"answers": ["9/9", "7", *answers[2:]]})["your-quiz"]
    assert report["steps"][0]["label"] == "blocked"
    _, before, after = report["reputation"][0]
    assert after < before


def test_an_equal_answer_written_differently_is_not_a_fault(page):
    quiz = page.get("/api/attacks").json()["quiz"]
    answers = [question["answer"] for question in quiz["questions"]]
    report = attack(page, "/your-quiz", {"answers": ["62/48", *answers[1:]]})["your-quiz"]
    assert answers[0] == "31/24"
    assert report["steps"][0]["label"] == "allowed"


def test_an_unreadable_answer_is_explained(page):
    response = page.post("/api/attacks/your-quiz", json={"answers": ["lots", "1", "1", "1", "1"]})
    assert response.status_code == 409
    assert "Answer 1" in response.json()["detail"]


@pytest.mark.parametrize(
    ("signer", "label"),
    [
        ("own_key", "blocked"),
        ("public_key", "blocked"),
        ("copied", "blocked"),
        ("stolen_key", "GOT THROUGH"),
    ],
)
def test_a_visitor_can_forge_a_message(page, signer, label):
    report = attack(page, "/your-message", {"signer": signer})["your-message"]
    assert report["steps"][0]["label"] == label
    victim = report["reputation"][1]
    assert victim[1] == victim[2]


def test_rejecting_good_work_is_explained_and_costs_nobody_trust(page):
    page.post("/api/task", json={"class_number": 2})
    wait_for(lambda: state(page)["task"]["status"] == "delivered")
    before = {a["name"]: a["score"] for a in state(page)["agents"]}
    page.post("/api/task/decision", json={"accepted": False})
    after = state(page)
    assert "found no faults" in after["task"]["ended_because"]
    assert {a["name"]: a["score"] for a in after["agents"]} == before


@pytest.mark.parametrize("status", [JobStatus.FAILED, JobStatus.CANCELLED])
def test_a_rejection_is_explained_whoever_was_at_fault(status):
    """When the diagnosis itself was wrong, the task fails but still has work to show."""
    data = {"job_id": "task", "faults": ["'x' is not the class's main mistake"]}
    disputed = Event(1, 0, "disputed", "teacher", "", data, "")
    studio = SimpleNamespace(
        task_id="task", desk=SimpleNamespace(job=lambda _: {"status": status, "output": {"a": 1}})
    )
    view = Studio._look_at_task(studio, [disputed])
    assert "the referee agreed. 'x' is not" in view["ended_because"]
