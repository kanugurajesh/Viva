import pytest
from google.genai import _interactions_errors as model_errors

from viva.agents import brain, gemini
from viva.agents.brain import BrainError, ReplayBrain
from viva.agents.gemini import LiveBrain
from viva.models import Quiz

GOOD = (
    '{"title": "Adding", "questions": '
    '[{"text": "1/4 + 2/4?", "expression": "1/4 + 2/4", "answer": "3/4"}]}'
)


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini.time, "sleep", lambda seconds: None)
    return LiveBrain("not-a-real-key", folder=tmp_path, record=True)


def answer_with(live, monkeypatch, replies):
    replies = iter(replies)
    monkeypatch.setattr(live, "_generate", lambda prompt, schema: next(replies))


def test_live_answers_can_be_replayed(live, monkeypatch, tmp_path):
    answer_with(live, monkeypatch, [GOOD])
    first = live.ask("author", "write a quiz", Quiz)
    assert ReplayBrain(tmp_path).ask("author", "write a quiz", Quiz) == first


def test_ordinary_live_runs_leave_the_recordings_alone(live, monkeypatch, tmp_path):
    live.record = False
    answer_with(live, monkeypatch, [GOOD])
    live.ask("author", "write a quiz", Quiz)
    assert list(tmp_path.iterdir()) == []


def test_malformed_answer_is_retried(live, monkeypatch):
    answer_with(live, monkeypatch, ["not json", GOOD])
    assert live.ask("author", "write a quiz", Quiz).questions[0].answer == "3/4"


def test_gives_up_instead_of_accepting_bad_output(live, monkeypatch, tmp_path):
    answer_with(live, monkeypatch, ["{}"] * gemini.MAX_ATTEMPTS)
    with pytest.raises(BrainError, match="gave up"):
        live.ask("author", "write a quiz", Quiz)
    assert list(tmp_path.iterdir()) == []


def test_replay_explains_a_missing_recording(tmp_path):
    with pytest.raises(BrainError, match="No recording"):
        ReplayBrain(tmp_path).ask("author", "never asked", Quiz)


def test_error_classes_still_exist_in_the_sdk():
    """They live in a private module, so an SDK upgrade could move them."""
    assert issubclass(model_errors.RateLimitError, model_errors.APIStatusError)


def test_replay_leaves_time_to_stop_an_author(live, monkeypatch, tmp_path):
    answer_with(live, monkeypatch, [GOOD, GOOD])
    for role in ("author", "checker"):
        live.ask(role, "a question", Quiz)
    pauses = []
    monkeypatch.setattr(brain.time, "sleep", pauses.append)
    for role in ("author", "checker"):
        ReplayBrain(tmp_path, pause=1.5).ask(role, "a question", Quiz)
    assert pauses == [6.0, 1.5]
