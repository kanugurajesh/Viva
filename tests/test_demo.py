"""The whole thing as a judge runs it: real processes, real HTTP, recorded model answers."""

import pytest

from viva.demo import demo, read_results


@pytest.fixture(autouse=True)
def replay(monkeypatch):
    monkeypatch.setenv("VIVA_MODE", "replay")


def test_the_demo_completes_from_a_clean_start(tmp_path, capsys):
    assert demo(tmp_path, None, class_number=0) == 0
    shown = capsys.readouterr().out
    assert "Record check: sound" in shown
    assert "- Instant Quizzes: Has not proven this skill yet" in shown


def test_class_results_can_come_from_a_spreadsheet(tmp_path):
    path = tmp_path / "class.csv"
    path.write_text("student,expression,answer\nStudent 1,1/2 ÷ 3/4,3/8\n", encoding="utf-8")
    assert read_results(path)[0].expression == "1/2 ÷ 3/4"
