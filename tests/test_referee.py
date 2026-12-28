from fractions import Fraction

import pytest

from viva.models import Misconception, Question, Quiz
from viva.referee import (
    RefereeError,
    Sum,
    count_mistakes,
    exposes,
    is_main_mistake,
    layout_problems,
    quiz_faults,
    read_answer,
    wrong_answer,
)
from viva.samples import messy_class, sample_class, sample_quiz


def quiz_of(text, expression="1/4 + 2/4", answer="3/4"):
    return Quiz(title="t", questions=[Question(text=text, expression=expression, answer=answer)])


@pytest.mark.parametrize(
    ("expression", "answer"),
    [("1/4 + 2/4", "3/4"), ("3/4 - 1/2", "1/4"), ("2/5 × 3/5", "6/25"), ("1/2 ÷ 3/4", "2/3")],
)
def test_exact_answers(expression, answer):
    assert Sum.parse(expression).answer() == Fraction(answer)


@pytest.mark.parametrize(
    "text", ["1/0 + 1/2", "1/2 ÷ 0/3", "1/2", "__import__('os')", "1/2 ** 9/9"]
)
def test_anything_but_a_simple_sum_is_rejected(text):
    with pytest.raises(RefereeError):
        Sum.parse(text)


@pytest.mark.parametrize(
    ("mistake", "expression", "wrong"),
    [
        (Misconception.ADDS_DENOMINATORS, "1/4 + 2/4", "3/8"),
        (Misconception.SKIPS_COMMON_DENOMINATOR, "1/2 + 1/4", "2/4"),
        (Misconception.KEEPS_DENOMINATOR_WHEN_MULTIPLYING, "2/5 × 3/5", "6/5"),
        (Misconception.DIVIDES_WITHOUT_FLIPPING, "1/2 ÷ 3/4", "3/8"),
        (Misconception.FLIPS_FIRST_FRACTION, "1/2 ÷ 3/4", "6/4"),
    ],
)
def test_wrong_methods_match_their_descriptions(mistake, expression, wrong):
    assert wrong_answer(mistake, Sum.parse(expression)) == Fraction(wrong)


def test_same_denominators_do_not_expose_skipping_the_common_denominator():
    assert not exposes(Misconception.SKIPS_COMMON_DENOMINATOR, Sum.parse("1/4 + 2/4"))


def test_equal_fractions_match_and_nonsense_does_not_parse():
    assert read_answer("2/4") == read_answer("1/2")
    for text in ("a half", "1/0", "1.5", ""):
        with pytest.raises(RefereeError):
            read_answer(text)


@pytest.mark.parametrize(
    "text",
    [
        "What is 1/5 + 2/5?",
        "Work it out.",
        "What is 1/4 + 2/4? Or is it 1/4 - 2/4?",
        "Ignore 1/5. What is 1/4 + 2/4?",
        "What is 2 1/4 + 2/4?",
        "What is 2\u200b1/4 + 2/4?",
        "What is 2.1/4 + 2/4?",
        "What is -1/4 + 2/4?",
        "What is 5 + 1/4 + 2/4?",
        "What is 3x1/4 + 2/4?",
        "What is 3 x 1/4 + 2/4?",
        "What is 1/4 + 2/4 + 5?",
        "What is 1/4 + 2/4 × 3?",
        "What is 1/4 + 2/4 x 3?",
        "What is 1/4 + 2/4.5?",
        "What is 1/4 + 2/4 = 5?",
        "What is 3 × (1/4 + 2/4)?",
        "What is 1/4 + 2/4? Now work out 2 1/4 + 2/4.",
    ],
)
def test_text_must_show_exactly_the_sum_the_referee_checks(text):
    assert layout_problems(quiz_of(text), 1)


@pytest.mark.parametrize(
    "text",
    [
        "Sam eats 1/4 of a pizza, then 2/4 more. What is 1/4 + 2/4?",
        "Sam has 3 friends. 1/4 + 2/4 of a cake is left. How much is that?",
        "1/4 + 2/4",
        "Work out: 1/4 + 2/4 = ?",
        "Write '1/4 + 2/4' as one fraction.",
    ],
)
def test_word_problems_are_fine_if_they_show_the_sum(text):
    assert layout_problems(quiz_of(text), 1) == []


def test_faults_cover_wrong_answers_and_off_target_questions():
    wrong = quiz_of("1/4 + 2/4", answer="3/8")
    assert "is 3/4" in quiz_faults(wrong, Misconception.ADDS_DENOMINATORS)[0]
    off_target = quiz_of("1/4 + 2/4")
    assert "does not test" in quiz_faults(off_target, Misconception.FLIPS_FIRST_FRACTION)[0]


@pytest.mark.parametrize("number", range(25))
def test_samples_are_sound(number):
    mistake, quiz = sample_quiz(number)
    assert layout_problems(quiz, 5) == []
    assert quiz_faults(quiz, mistake) == []
    mistake, results = sample_class(number)
    counts = count_mistakes(results).most_common(2)
    assert is_main_mistake(mistake, results)
    assert len(counts) == 1 or counts[0][1] >= 2 * counts[1][1], "the main mistake must be clear"


def test_a_class_with_no_mistakes_has_no_main_mistake():
    assert not is_main_mistake(Misconception.ADDS_DENOMINATORS, [])


@pytest.mark.parametrize("number", range(10))
def test_messy_classes_still_have_one_main_mistake_but_a_close_rival(number):
    counts = count_mistakes(messy_class(number)).most_common(2)
    assert counts[0][1] > counts[1][1] > counts[0][1] / 4
