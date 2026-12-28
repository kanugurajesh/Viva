"""Closing Viva and starting it again must keep the network, and what a person decided about it."""

import argparse
import time

import pytest

from viva import cli
from viva.agents.roster import CLASSROOM
from viva.cli import run_dashboard, start_afresh
from viva.hub.store import JobStatus
from viva.launch import LaunchError, LocalNetwork, token_in
from viva.samples import sample_class
from viva.studio import Studio


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("VIVA_MODE", "replay")
    monkeypatch.setenv("VIVA_HOME", str(tmp_path))
    return tmp_path


def start(home):
    return LocalNetwork(home / "network", CLASSROOM, surprise_rate=0)


def wait_for(ready, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(0.2)
    raise AssertionError("This took too long")


def test_a_stopped_network_starts_again_still_stopped_and_finishes_its_task(home):
    with start(home) as network:
        studio = Studio(network, home)
        wait_for(lambda: studio.state()["team_ready"])
        task = studio.post_task(sample_class(0)[1])
        boaster = next(a for a in network.operator.agents() if a["name"] == "Instant Quizzes")
        network.operator.command("stop", boaster["agent_id"], "test")
        network.operator.command("stop", None, "test")

    with start(home) as network:
        studio = Studio(network, home)
        state = studio.state()
        assert state["network_stopped"]
        assert (state["task"]["job_id"], state["task"]["paused"]) == (task, True)

        network.operator.command("resume", None, "test")
        wait_for(lambda: studio.state()["task"]["status"] == JobStatus.DELIVERED)
        studio.desk.decide(task, True, "test")

    with start(home) as network:
        assert Studio(network, home).state()["task"] is None, "that task is over"


def test_a_second_start_leaves_the_running_network_alone(home):
    args = argparse.Namespace(fresh=True, port=8400, pause=0, no_browser=True)
    with LocalNetwork(home / "network", {}) as network:
        with pytest.raises(LaunchError, match="already running"):
            run_dashboard(args)
        assert (home / "network" / "hub.url").read_text() == network.url


def test_a_second_start_opens_the_running_dashboard_with_its_key(home, monkeypatch, capsys):
    """How somebody gets back in from a browser that has never had the key."""
    opened = []
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    args = argparse.Namespace(fresh=False, port=8400, pause=0, no_browser=False)
    with LocalNetwork(home / "network", {}) as network:
        (home / "network" / "dashboard.url").write_text("http://127.0.0.1:8555/")
        assert run_dashboard(args) == 0
        assert (home / "network" / "hub.url").read_text() == network.url
    link = f"http://127.0.0.1:8555/#{token_in(home / 'network')}"
    assert opened == [link]
    assert link in capsys.readouterr().out


def test_starting_afresh_keeps_the_dashboards_link(home):
    folder = home / "network"
    token = token_in(folder)
    (folder / "hub.db").write_text("the old record")
    start_afresh(folder)
    assert token_in(folder) == token
    assert not (folder / "hub.db").exists()
    assert len(list((home / "runs").glob("old-network-*/hub.db"))) == 1, "the old one is kept"


def test_a_port_in_use_is_explained(home):
    with LocalNetwork(home / "elsewhere", {}) as other:
        port = int(other.url.rsplit(":", 1)[1])
        args = argparse.Namespace(fresh=False, port=port, pause=0, no_browser=True)
        with pytest.raises(LaunchError, match=f"Port {port} is in use"):
            run_dashboard(args)
    assert not (home / "network").exists()
