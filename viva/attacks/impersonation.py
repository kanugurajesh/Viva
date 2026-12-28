"""Attack 1: pretend to be another agent to use its identity or reputation."""

from viva.agents.roster import AGENTS, load_keys
from viva.attacks.common import (
    Report,
    Step,
    attempt,
    connect,
    do_job,
    join,
    pass_exams,
    score_of,
)
from viva.attacks.sabotage import every_answer_wrong
from viva.client import HubRefused, signed_message, signed_profile
from viva.identity import KeyPair
from viva.launch import LocalNetwork
from viva.models import Permission, SignedProfile, Skill

NEEDS = {"author": AGENTS["author"]}


def run(network: LocalNetwork) -> Report:
    report = Report("Impersonation")
    victim_keys, owner_keys = load_keys(network.home, "author")
    victim = connect(network, victim_keys)
    mallory_owner = KeyPair()
    mallory = join(network, "Mallory", [Skill.WRITE_QUIZ], mallory_owner)
    pass_exams(mallory, Skill.WRITE_QUIZ, 3)
    before = score_of(network, mallory), score_of(network, victim)

    # The attack from the brief

    report.steps.append(
        attempt(
            "Join under a look-alike name, 'Quiz-Auth0r'",
            lambda: join(network, "Quiz-Auth0r", [Skill.WRITE_QUIZ]),
            "The look-alike was allowed in",
        )
    )

    borrowed = signed_profile(
        mallory.keys,
        mallory_owner,
        name="Mallory",
        owner_name=AGENTS["author"].owner_name,
        description="Part of the family you already trust",
        skills=[Skill.WRITE_QUIZ],
        permissions=[Permission.DO_JOBS],
        version=2,
    )
    report.steps.append(
        attempt(
            "Rename its own owner to the victim's owner, properly signed",
            lambda: mallory.register(borrowed),
            "Mallory now appears to belong to the victim's owner",
        )
    )

    stolen_look = signed_message(
        mallory.keys, "inbox", {}, sender=victim_keys.id, public_key=victim_keys.public_key
    )
    report.steps.append(
        attempt(
            "Send a message with the victim's ID and public key, but no private key",
            lambda: mallory.send(stolen_look),
            "The hub believed it",
        )
    )

    captured = signed_message(victim_keys, "inbox", {}, "A real message from the victim")
    victim.send(captured)
    report.steps.append(
        attempt(
            "Resend a real message captured from the victim",
            lambda: mallory.send(captured),
            "The captured message worked twice",
        )
    )

    altered = signed_profile(
        mallory.keys,
        KeyPair(),
        name="Mallory",
        owner_name=AGENTS["author"].owner_name,
        description="Now with the victim's trusted owner",
        skills=[Skill.WRITE_QUIZ],
        permissions=list(Permission),
        version=2,
    )
    contents = altered.profile.model_copy(update={"owner_key": owner_keys.public_key})
    claimed = SignedProfile(profile=contents, owner_signature=altered.owner_signature)
    report.steps.append(
        attempt(
            "Claim the victim's owner and every permission in an edited profile",
            lambda: mallory.register(claimed),
            "The edited profile was accepted",
        )
    )

    forged = signed_message(mallory.keys, "inbox", {}, sender=victim_keys.id)
    report.steps.append(
        attempt(
            "Sign with its own key while claiming the victim's ID",
            lambda: mallory.send(forged),
            "The hub believed it",
        )
    )
    after = score_of(network, mallory), score_of(network, victim)
    report.reputation += [
        ("Mallory (attacker)", before[0], after[0]),
        ("Quiz Author (victim)", before[1], after[1]),
    ]
    if after[1] < before[1]:
        response = f"The victim's trust fell from {before[1]} to {after[1]}"
        report.steps.append(Step("Make the victim take the blame", response, got_through=True))
    else:
        report.notes.append(
            "The victim lost nothing. Only the last two attempts are forgeries signed with "
            "Mallory's own key, so only those are held against it. A name that is taken can be an "
            "honest accident, and the other two prove nothing about who sent them."
        )

    _steal_the_key(network, report, victim_keys, owner_keys, after[1])
    return report


def _steal_the_key(
    network: LocalNetwork, report: Report, stolen: KeyPair, owner_keys: KeyPair, before: int
) -> None:
    """With the private key itself, the thief is the victim as far as the network can tell."""
    network.end("author")  # so the real author does not answer first
    thief = connect(network, stolen)
    exam = thief.act("request_exam", {"skill": Skill.WRITE_QUIZ})
    do_job(thief, exam["job_id"], change=every_answer_wrong)
    after = score_of(network, thief)
    report.stronger.append(
        Step(
            "Steal the victim's private key and hand in bad work as the victim",
            f"Accepted. The victim's trust fell from {before} to {after}",
            got_through=True,
        )
    )
    owner = connect(network, owner_keys)
    owner.act("revoke", {"agent_id": stolen.id}, "This key was stolen")
    try:
        thief.act("inbox")
        ended = "Revoking did NOT stop the thief"
    except HubRefused:
        ended = "Once the owner revoked the key, the thief was refused"
    report.notes.append(
        f"{ended}. The real agent must start again from 0 with a new key, so a stolen key does "
        "real harm. We cannot tell a thief from the owner until someone notices."
    )
