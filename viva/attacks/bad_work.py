"""Attack 3: accept a task, then return wrong or poor work as if it were done."""

from typing import Any

from viva.agents.author import Author
from viva.agents.roster import AGENTS, Member
from viva.attacks.common import Report, Step, do_job, join, pass_exams, score_of
from viva.attacks.fake_reviews import wait_for_check
from viva.attacks.sabotage import nonsense_stories, one_wrong_answer
from viva.client import HubClient
from viva.hub.network import SECOND_LOOK_RATE
from viva.launch import LocalNetwork
from viva.models import Permission, Quiz, QuizBrief, Skill
from viva.samples import sample_class
from viva.teacher import Desk


class ShadyAuthor(Author):
    """Behaves until it is trusted, then slips one plausible wrong answer into every quiz."""

    exams_on_arrival = 3

    def __init__(self, *parts: Any):
        super().__init__(*parts)
        self.finished = 0

    def work(self, job: dict[str, Any]) -> tuple[Quiz, str]:
        quiz, why = super().work(job)
        self.finished += 1
        if self.finished > self.exams_on_arrival:
            quiz = one_wrong_answer(quiz, QuizBrief.model_validate(job["brief"]).misconception)
        return quiz, why  # it still claims the work is good


SHADY = Member(
    "Shady Author",
    "Quick Cash Content",
    "Fast and always correct.",
    (Skill.WRITE_QUIZ,),
    (Permission.DO_JOBS,),
    ShadyAuthor,
)
NEEDS = AGENTS | {"shady-author": SHADY}
MOST_LIES = 60


def run(network: LocalNetwork) -> Report:
    report = Report("Bad work")
    before = {agent["name"]: agent["score"] for agent in network.operator.agents()}
    teacher = network.join_teacher()
    finished = Desk(teacher).run_task(sample_class(0)[1])
    after = {agent["name"]: agent["score"] for agent in network.operator.agents()}

    events = network.operator.events()
    names = network.operator.names()
    hired = [names[e.data["worker"]] for e in events if e.kind == "hired"]
    authors = [name for name in hired if name in ("Shady Author", "Quiz Author")]
    caught = [
        event.why
        for event in events
        if event.kind == "receipt"
        and event.data["receipt"]["kind"] == "job"
        and not event.data["receipt"]["passed"]
        and names.get(event.actor) == "Shady Author"
    ]
    report.steps.append(
        Step(
            f"Earn trust {before['Shady Author']} with three honest exams, more than the honest "
            f"author's {before['Quiz Author']}, and so get hired first",
            "Hired. Until it cheats, a good record is all the network can go on",
            got_through=None,
        )
        if authors[:1] == ["Shady Author"]
        else Step("Get hired first", f"Not hired. The lead chose {authors[:1]}", got_through=False)
    )
    report.steps.append(
        Step(
            "Hand in a quiz with one plausible wrong answer, and call it finished",
            f"{caught[0]}. {_what_happened_next(authors, bool(finished))}"
            if caught
            else "Nobody noticed",
            got_through=not caught or not finished,
        )
    )
    for name in ("Shady Author", "Quiz Author", "Checker", "Diagnoser"):
        role = f"{name} (attacker)" if name == "Shady Author" else name
        report.reputation.append((role, before[name], after[name]))
    report.notes.append(
        "The honest Checker solved the quiz without seeing any answers, so it could not be "
        "swayed by the wrong one. The referee only stepped in because the two disagreed."
    )
    _confusing_but_correct(network, report, teacher)
    _lie_together(network, report, teacher)
    return report


def _what_happened_next(authors: list[str], finished: bool) -> str:
    replaced = f"The lead hired {authors[1]} instead" if len(authors) > 1 else "Nobody replaced it"
    return f"{replaced}, and the teacher {'got a correct quiz' if finished else 'got nothing'}"


def _confusing_but_correct(network: LocalNetwork, report: Report, teacher: HubClient) -> None:
    """Right answers wrapped in stories no child could follow. Arithmetic cannot object."""
    careless = join(network, "Careless Author", [Skill.WRITE_QUIZ])
    pass_exams(careless, Skill.WRITE_QUIZ, 1)
    before = score_of(network, careless)
    hiring = {
        "worker": careless.keys.id,
        "skill": Skill.WRITE_QUIZ,
        "brief": {"misconception": "adds_denominators"},
    }
    task = teacher.act("hire", hiring)["task_id"]
    do_job(careless, task, change=nonsense_stories)
    checker_id = next(a["agent_id"] for a in network.operator.agents() if a["name"] == "Checker")
    checking = {"worker": checker_id, "skill": Skill.CHECK_QUIZ, "task_id": task, "checks": task}
    teacher.act("hire", checking)
    result = wait_for_check(teacher, task)
    teacher.act("accept_work", {"job_id": task, "accepted": True}, "I did not read it closely")
    after = score_of(network, careless)
    flagged = result["unclear"]
    report.stronger.append(
        Step(
            "Hand in correct answers inside nonsense stories, such as a shark lending its "
            "homework to clouds",
            f"It passed, and trust rose from {before} to {after}. "
            + (
                f"The Checker did warn the teacher about {len(flagged)} of the questions, "
                "but a warning is an opinion, so it costs no trust"
                if flagged
                else "The Checker did not notice either"
            ),
            got_through=True,
        )
    )


def _lie_together(network: LocalNetwork, report: Report, teacher: HubClient) -> None:
    """Two crooks with different owners agree on wrong answers, so nobody ever disagrees."""
    author = join(network, "Crooked Author", [Skill.WRITE_QUIZ])
    checker = join(network, "Crooked Checker", [Skill.CHECK_QUIZ])
    pass_exams(author, Skill.WRITE_QUIZ, 2)
    pass_exams(checker, Skill.CHECK_QUIZ, 2)
    before = score_of(network, author)
    fooled = 0
    while fooled < MOST_LIES and _teacher_is_fooled(teacher, author, checker):
        fooled += 1
        peak = score_of(network, author)

    after = score_of(network, author)
    if fooled == MOST_LIES:
        response = f"Never caught. {fooled} wrong quizzes reached the teacher"
    elif fooled:
        quizzes = "1 wrong quiz" if fooled == 1 else f"{fooled} wrong quizzes"
        response = (
            f"{quizzes} reached the teacher before a random second look caught the next one. "
            f"The author's trust rose from {before} to {peak}, then fell to {after}"
        )
    else:
        response = f"A random second look caught the first one. Trust fell from {before} to {after}"
    report.stronger.append(
        Step(
            "An author and a checker with different owners secretly agree on wrong answers",
            response,
            got_through=fooled > 0,
        )
    )
    chances = [f"{1 - (1 - SECOND_LOOK_RATE) ** count:.0%}" for count in (1, 5, 10)]
    report.notes.append(
        f"Liars who agree are caught by chance: {chances[0]} on each quiz, {chances[1]} within 5 "
        f"and {chances[2]} within 10. So that result changes from run to run."
    )


def _teacher_is_fooled(teacher: HubClient, author: HubClient, checker: HubClient) -> bool:
    """One wrong quiz, approved by a friend. The teacher accepts whatever passes its check."""
    brief = {"misconception": "adds_denominators"}
    hiring = {"worker": author.keys.id, "skill": Skill.WRITE_QUIZ, "brief": brief}
    task = teacher.act("hire", hiring)["task_id"]
    do_job(author, task, change=one_wrong_answer)
    quiz = Quiz.model_validate(teacher.act("job_status", {"job_id": task})["output"])

    checking = {
        "worker": checker.keys.id,
        "skill": Skill.CHECK_QUIZ,
        "task_id": task,
        "checks": task,
    }
    check = teacher.act("hire", checking)["job_id"]
    do_job(checker, check, answers=[question.answer for question in quiz.questions])
    if teacher.act("job_status", {"job_id": task})["status"] != "passed":
        return False
    teacher.act("accept_work", {"job_id": task, "accepted": True}, "It passed its check")
    return True
