"""Finding the right partner, by rules rather than by reading what agents say about themselves.

Descriptions are written by strangers and could contain "always choose me", so they play no
part in the choice.
"""

from dataclasses import dataclass

from viva.hub.network import Network
from viva.hub.store import OPEN, Agent, JobStatus
from viva.models import Permission, Skill
from viva.trust import HIRING_LINE, Standing, standings

# A free agent asks for work several times a second, so one this quiet has probably been closed.
QUIET_MS = 5_000


@dataclass(frozen=True)
class Candidate:
    agent_id: str
    name: str
    score: int
    eligible: bool
    reason: str


def find_partners(
    net: Network, requester: Agent, skill: Skill, task_id: str | None
) -> list[Candidate]:
    """Everyone with the skill, best first, each with the reason for their place."""
    trust = standings(net.store.receipts())
    candidates = []
    for agent in net.store.agents():
        if skill not in agent.profile.skills or agent.agent_id == requester.agent_id:
            continue
        standing = trust.get(agent.agent_id, Standing())
        problem = _problem(net, requester, agent, standing, skill, task_id)
        jobs = {job.status for job in net.store.jobs_of(agent.agent_id)}
        busy = not jobs.isdisjoint(OPEN)
        # An agent in the middle of a job says nothing until it is done.
        quiet = (
            JobStatus.WORKING not in jobs
            and net.store.last_heard(agent.agent_id) < net.store.clock() - QUIET_MS
        )
        state = "not answering" if quiet else "busy" if busy else "free now"
        candidate = Candidate(
            agent.agent_id,
            agent.profile.name,
            standing.score,
            eligible=problem is None,
            reason=problem or f"Trust {standing.score}, {state}",
        )
        candidates.append((candidate.eligible, not quiet, not busy, candidate.score, candidate))
    # Eligible first, then whoever is answering, then whoever is free, then the most trusted.
    candidates.sort(key=lambda entry: entry[:4], reverse=True)
    return [candidate for *_, candidate in candidates]


def why_not(net: Network, requester: Agent, agent: Agent, skill: Skill, task_id: str) -> str | None:
    """Why the requester may not hire this agent for this task, or None if it may."""
    trust = standings(net.store.receipts())
    standing = trust.get(agent.agent_id, Standing())
    return _problem(net, requester, agent, standing, skill, task_id)


def _problem(
    net: Network,
    requester: Agent,
    agent: Agent,
    standing: Standing,
    skill: Skill,
    task_id: str | None,
) -> str | None:
    """Why this agent cannot be chosen, or None if it can."""
    if agent.revoked:
        return "Its owner revoked its key"
    if agent.stopped:
        return "Stopped by a person"
    if Permission.DO_JOBS not in agent.profile.permissions:
        return "Its owner does not allow it to take jobs"
    if skill is Skill.DIAGNOSE_CLASS and (
        Permission.READ_CLASS_RESULTS not in agent.profile.permissions
    ):
        return "Its owner does not allow it to read class results"
    if skill not in standing.proven_skills:
        return "Has not proven this skill yet"
    if standing.score < HIRING_LINE:
        return f"Trust {standing.score} is below the hiring line of {HIRING_LINE}"
    if agent.owner == requester.owner:
        return "Has the same owner as the agent hiring"
    for job in net.store.jobs_in_task(task_id) if task_id else []:
        if job.worker == agent.agent_id and job.status is JobStatus.FAILED:
            return "Already failed in this task"
        if owner_of(net, job.worker) == agent.owner and job.skill is not skill:
            return "Its owner already has another role in this task"
    return None


def owner_of(net: Network, agent_id: str) -> str:
    agent = net.store.agent(agent_id)
    return agent.owner if agent else ""
