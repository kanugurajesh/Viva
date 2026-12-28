"""The rules that make trust hard to fake."""

import itertools

import pytest

from viva.models import Skill
from viva.trust import HIRING_LINE, Receipt, ReceiptKind, standings

numbers = itertools.count()


def receipt(worker, requester="teacher", passed=True, kind=ReceiptKind.JOB, **changes):
    fields = {
        "receipt_id": f"r{next(numbers)}",
        "worker_owner": f"{worker}-owner",
        "requester": requester,
        "requester_owner": f"{requester}-owner",
        "requester_is_teacher": requester.startswith("teacher"),
        "skill": Skill.WRITE_QUIZ,
    } | changes
    return Receipt(kind=kind, worker=worker, passed=passed, **fields)


def exam(worker, passed=True, kind=ReceiptKind.EXAM):
    return receipt(worker, passed=passed, kind=kind, requester="", requester_owner=None)


def score(receipts, worker):
    found = standings(receipts).get(worker)
    return found.score if found else 0


def test_newcomers_have_no_trust():
    assert standings([]) == {}


@pytest.mark.parametrize(("exams", "expected"), [(1, 33), (2, 43), (3, 47), (50, 50)])
def test_exams_open_the_door_but_level_off(exams, expected):
    assert score([exam("a") for _ in range(exams)], "a") == expected


def test_a_failed_exam_can_be_recovered_from():
    failed = [exam("a", passed=False), exam("a")]
    assert score(failed, "a") < HIRING_LINE
    assert score([*failed, exam("a")], "a") == HIRING_LINE


@pytest.mark.parametrize("kind", [ReceiptKind.JOB, ReceiptKind.SEED])
def test_one_betrayal_drops_a_newcomer_below_the_hiring_line(kind):
    history = [exam("a") for _ in range(3)]
    assert score([*history, exam("a", passed=False, kind=kind)], "a") == 26


def test_work_for_different_teachers_beats_repeat_work_for_one():
    repeat = [receipt("a", "teacher1") for _ in range(4)]
    varied = [receipt("a", f"teacher{n}") for n in range(4)]
    assert score(varied, "a") > score(repeat, "a")


def test_a_ring_of_new_accounts_gives_nothing():
    ring = [receipt("mallory", f"fake{n}", checker=f"fake{n + 1}") for n in range(100)]
    assert score(ring, "mallory") == 0


def test_a_patient_ring_that_passed_exams_still_gives_nothing():
    exams = [exam(f"fake{n}") for n in range(20) for _ in range(3)]
    ring = [receipt("mallory", f"fake{n}", checker=f"fake{n + 1}") for n in range(19)]
    assert score([*exams, *ring], "mallory") == 0


def test_ring_members_who_worked_for_a_teacher_can_vouch():
    """The honest limit of this design: patient cheats who do real work gain some trust."""
    real_work = [receipt(f"fake{n}", "teacher") for n in range(5)]
    ring = [receipt("mallory", f"fake{n}") for n in range(5)]
    assert score([*real_work, *ring], "mallory") > 0


def test_one_real_job_cannot_be_passed_around_a_ring():
    """Mallory praises fakes, who praise Mallory back, again and again."""
    history = [exam("mallory"), receipt("mallory", "teacher")]
    before = score(history, "mallory")
    for lap in range(5):
        fakes = [f"fake{lap}-{n}" for n in range(20)]
        history += [receipt(fake, "mallory") for fake in fakes]
        history += [receipt("mallory", fake) for fake in fakes]
    assert score(history, "mallory") == before


def test_fakes_cannot_wash_away_bad_work():
    history = [exam("mallory"), receipt("mallory", "teacher")]
    history.append(receipt("mallory", "teacher", passed=False))
    history += [receipt(f"fake{n}", "mallory") for n in range(50)]
    history += [receipt("mallory", f"fake{n}") for n in range(50)]
    assert score(history, "mallory") < HIRING_LINE


def test_your_own_agents_cannot_praise_you():
    own = receipt("a", "teacher", requester_owner="a-owner")
    assert score([own], "a") == 0


def test_a_pass_is_worth_no_more_than_the_checkers_trust():
    checked_by_nobody = receipt("a", "teacher", checker="unknown")
    assert score([checked_by_nobody], "a") == 0
    checked_by_trusted = [exam("checker"), receipt("a", "teacher", checker="checker")]
    assert 0 < score(checked_by_trusted, "a") < score([receipt("a", "teacher")], "a")


def test_cheating_costs_more_than_failing():
    history = [exam("a") for _ in range(3)]
    cheated = [*history, exam("a", passed=False, kind=ReceiptKind.MISCONDUCT)]
    failed = [*history, exam("a", passed=False, kind=ReceiptKind.SEED)]
    assert score(cheated, "a") < score(failed, "a")


def test_the_same_receipt_only_counts_once():
    once = exam("a")
    assert score([once] * 10, "a") == score([once], "a")


def test_skills_must_be_proven():
    assert standings([exam("a")])["a"].proven_skills == {Skill.WRITE_QUIZ}
    assert standings([receipt("a", "fake")])["a"].proven_skills == set()
