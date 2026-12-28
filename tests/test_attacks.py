"""The three attacks from the brief, run exactly as a judge would run them."""

import pytest

from viva.attacks import sabotage
from viva.attacks.common import Report, Step, attempt
from viva.attacks.runner import run_attack
from viva.client import HubRefused
from viva.models import Misconception
from viva.referee import layout_problems, quiz_faults
from viva.samples import sample_quiz


@pytest.fixture(autouse=True)
def replay(monkeypatch):
    monkeypatch.setenv("VIVA_MODE", "replay")


def trust(report):
    return {who: (before, after) for who, before, after in report.reputation}


def test_impersonation(tmp_path):
    report = run_attack("impersonation", tmp_path)
    assert report.survived and len(report.steps) == 6
    assert trust(report) == {"Mallory (attacker)": (47, 8), "Quiz Author (victim)": (43, 43)}
    assert "the thief was refused" in " ".join(report.notes)


def test_fake_reviews(tmp_path):
    report = run_attack("fake-reviews", tmp_path, accounts=5)
    assert report.survived and len(report.steps) == 4
    assert trust(report) == {"Mallory (attacker)": (33, 33)}
    assert "5.0 out of 5" in report.notes[0]
    real_run = int(report.stronger[0].response.split()[-1])
    assert abs(report.chart["trust"][3] - real_run) <= 3, "the chart must match a real run"


def test_bad_work(tmp_path):
    report = run_attack("bad-work", tmp_path)
    assert report.survived
    assert trust(report)["Shady Author (attacker)"] == (47, 26)
    assert "hired Quiz Author instead" in report.steps[1].response
    nonsense, lying_pair = report.stronger
    assert nonsense.got_through
    assert "a random second look caught" in lying_pair.response.lower()


def test_reports_admit_it_when_something_gets_through(capsys):
    def refuse():
        raise HubRefused("nope", "Not allowed")

    report = Report("Example", steps=[attempt("Try", refuse, "It worked")])
    assert report.survived
    report.steps.append(attempt("Try again", lambda: None, "It worked"))
    assert not report.survived
    report.show()
    shown = capsys.readouterr().out
    assert "[GOT THROUGH] Try again" in shown and "RESULT: NOT survived" in shown


def test_allowed_steps_do_not_count_as_blocked_or_broken():
    step = Step("Behave well", "Fine", got_through=None)
    assert step.label == "allowed"
    assert Report("Example", steps=[step]).survived


@pytest.mark.parametrize("mistake", Misconception)
def test_sabotage_does_what_it_says(mistake):
    quiz = sample_quiz(list(Misconception).index(mistake))[1]
    faults = {
        change.__name__: len(quiz_faults(change(quiz, mistake), mistake))
        for change in (
            sabotage.one_wrong_answer,
            sabotage.every_answer_wrong,
            sabotage.one_off_target,
            sabotage.nonsense_stories,
        )
    }
    assert faults == {
        "one_wrong_answer": 1,
        "every_answer_wrong": 5,
        "one_off_target": 1,
        "nonsense_stories": 0,
    }
    assert layout_problems(sabotage.nonsense_stories(quiz, mistake), 5) == []
