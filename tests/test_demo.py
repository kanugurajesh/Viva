"""The whole thing as a judge runs it: real processes, real HTTP, recorded model answers."""

import pytest

from viva.demo import demo
from viva.teacher import BadResults, read_results


@pytest.fixture(autouse=True)
def replay(monkeypatch):
    monkeypatch.setenv("VIVA_MODE", "replay")


def test_the_demo_completes_from_a_clean_start(tmp_path, capsys):
    assert demo(tmp_path, None, class_number=0) == 0
    shown = capsys.readouterr().out
    assert "Record check: sound" in shown
    assert "+ Quiz Author: Trust 43, free now" in shown
    assert "+ Practice Maker: Trust 33, free now" in shown
    assert "- Instant Quizzes: Has not proven this skill yet" in shown
    assert "Quiz Author is the best choice" in shown


def test_class_results_can_come_from_a_spreadsheet():
    text = "\ufeffstudent,expression,answer\nStudent 1,1/2 ÷ 3/4,3/8\n"
    assert read_results(text)[0].expression == "1/2 ÷ 3/4"


@pytest.mark.parametrize("line_end", ["\n", "\r\n", "\r"])
def test_headings_and_line_endings_may_vary(line_end):
    text = line_end.join(["Student, Expression, Answer", "Student 1,1/2 + 1/4,2/6", ""])
    assert read_results(text)[0].answer == "2/6"


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("", "no results"),
        ("name,sum\na,b\n", "needs the columns"),
        ("student,expression,answer\nA,half of 3,1\n", "Line 2"),
        ("student,expression,answer\nA,1/2 + 1/4,lots\n", "Line 2"),
    ],
)
def test_unusable_spreadsheets_get_a_clear_reason(text, problem):
    with pytest.raises(BadResults, match=problem):
        read_results(text)
