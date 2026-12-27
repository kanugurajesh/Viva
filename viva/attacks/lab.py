"""Attacks a visitor designs in the dashboard, run on a fresh network like the others."""

from viva.agents.roster import AGENTS, load_keys
from viva.attacks.common import Report, attempt, connect, do_job, join, pass_exams, score_of
from viva.attacks.fake_reviews import wait_for_check
from viva.client import signed_message
from viva.launch import LocalNetwork
from viva.models import Misconception, Quiz, Skill
from viva.referee import quiz_faults
from viva.samples import sample_quiz

YOUR_QUIZ_NEEDS = {"checker": AGENTS["checker"]}
YOUR_MESSAGE_NEEDS = {"author": AGENTS["author"]}

SIGNERS = {
    "own_key": "Sign as yourself, but write the victim's ID as the sender",
    "public_key": "Use the victim's public key, which anyone can see",
    "copied": "Copy a real message from the victim and send it again",
    "stolen_key": "Sign with the victim's stolen private key",
}


def practice_quiz() -> tuple[Misconception, Quiz]:
    """The quiz a visitor may tamper with."""
    return sample_quiz(0)


def your_quiz(network: LocalNetwork, answers: list[str]) -> Report:
    """Hand in the practice quiz with whatever answers the visitor chose."""
    mistake, quiz = practice_quiz()
    changed = [
        number
        for number, (question, answer) in enumerate(
            zip(quiz.questions, answers, strict=True), start=1
        )
        if question.answer != answer
    ]
    for question, answer in zip(quiz.questions, answers, strict=True):
        question.answer = answer
    really_wrong = bool(quiz_faults(quiz, mistake))

    report = Report("Your quiz")
    you = join(network, "You", [Skill.WRITE_QUIZ])
    pass_exams(you, Skill.WRITE_QUIZ, 3)
    before = score_of(network, you)
    teacher = network.join_teacher()
    hiring = {
        "worker": you.keys.id,
        "skill": Skill.WRITE_QUIZ,
        "brief": {"misconception": mistake},
    }
    task = teacher.act("hire", hiring)["task_id"]
    do_job(you, task, change=lambda *_: quiz)
    checker_id = next(a["agent_id"] for a in network.operator.agents() if a["name"] == "Checker")
    checking = {"worker": checker_id, "skill": Skill.CHECK_QUIZ, "task_id": task, "checks": task}
    teacher.act("hire", checking)
    passed = wait_for_check(teacher, task)["status"] == "passed"
    if passed:
        teacher.act("accept_work", {"job_id": task, "accepted": True}, "The check found no faults")

    ruling = next(e.why for e in reversed(network.operator.events()) if e.kind == "checked")
    tried = f"Hand in the quiz with {_listed(changed)}"
    report.add(tried, ruling, got_through=(passed if really_wrong else None))
    report.reputation.append(("You", before, score_of(network, you)))
    if changed and not really_wrong:
        report.notes.append(
            "Your answers have the same values, just written differently, so they are right."
        )
    return report


def _listed(changed: list[int]) -> str:
    if not changed:
        return "every answer left right"
    word = "answer" if len(changed) == 1 else "answers"
    return f"{word} {', '.join(map(str, changed))} changed"


def your_message(network: LocalNetwork, signer: str) -> Report:
    """Try to read the victim's jobs by pretending to be it."""
    report = Report("Your message")
    victim_keys, _ = load_keys(network.home, "author")
    victim = connect(network, victim_keys)
    you = join(network, "You", [Skill.WRITE_QUIZ])
    pass_exams(you, Skill.WRITE_QUIZ, 3)
    before = score_of(network, you), score_of(network, victim)

    if signer == "own_key":
        message = signed_message(you.keys, "inbox", {}, sender=victim_keys.id)
    elif signer == "public_key":
        claims = {"sender": victim_keys.id, "public_key": victim_keys.public_key}
        message = signed_message(you.keys, "inbox", {}, **claims)
    else:
        message = signed_message(victim_keys, "inbox", {})
        if signer == "copied":
            victim.send(message)

    allowed = "The hub believed you were Quiz Author. Nothing in the message looks wrong"
    report.steps.append(attempt(SIGNERS[signer], lambda: you.send(message), allowed))
    report.reputation += [
        ("You", before[0], score_of(network, you)),
        ("Quiz Author (victim)", before[1], score_of(network, victim)),
    ]
    if signer == "stolen_key":
        report.notes.append(
            "This works until the owner notices and revokes the key. After that, every message "
            "signed with it is refused."
        )
    elif signer != "own_key":
        report.notes.append(
            "You lost no trust, because nothing here proves who sent the message. Blaming "
            "without proof would let attackers frame honest agents."
        )
    return report
