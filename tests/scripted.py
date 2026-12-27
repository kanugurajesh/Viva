"""Agents that follow a script instead of a model, for testing the network itself."""

from viva.client import HubClient
from viva.models import Misconception, Permission, Skill
from viva.referee import Sum, count_mistakes
from viva.samples import sample_class, sample_quiz

HIRE, WORK, READ = Permission.HIRE_AGENTS, Permission.DO_JOBS, Permission.READ_CLASS_RESULTS


def quiz_for(mistake, count=5):
    """A sound quiz for any mistake."""
    number = list(Misconception).index(Misconception(mistake))
    return sample_quiz(number, count)[1].model_dump()


def spoil(quiz):
    """The same quiz with one wrong answer."""
    quiz["questions"][1]["answer"] = "99/7"
    return quiz


def right_answers(brief):
    answers = [str(Sum.find(text).answer()) for text in brief["questions"]]
    return {"answers": answers}


def do_job(client: HubClient, job_id=None, change=lambda output: output):
    """Accept one waiting job, do it properly, then apply `change` before handing it in."""
    waiting = client.act("inbox")["jobs"]
    job = next(j for j in waiting if j["status"] == "offered" and job_id in (None, j["job_id"]))
    client.act("accept", {"job_id": job["job_id"]})
    if job["skill"] == Skill.WRITE_QUIZ:
        output = quiz_for(job["brief"]["misconception"], job["brief"]["question_count"])
    elif job["skill"] == Skill.CHECK_QUIZ:
        output = right_answers(job["brief"])
    else:
        rows = client.act("read_class_results", {"job_id": job["job_id"]})["student_results"]
        output = {"misconception": diagnose(rows), "summary": "Counted the wrong answers"}
    client.act("deliver", {"job_id": job["job_id"], "output": change(output)})
    return job["job_id"]


def diagnose(rows):
    from viva.models import StudentAnswer

    return count_mistakes([StudentAnswer(**row) for row in rows]).most_common(1)[0][0]


def pass_exams(client, skill, count=2):
    for _ in range(count):
        do_job(client, client.act("request_exam", {"skill": skill})["job_id"])


class Cast:
    """A teacher and three honest agents who have each passed two exams."""

    def __init__(self, world):
        self.world = world
        self.teacher = world.join("Demo Teacher", skills=[], permissions=[HIRE])
        world.operator("approve-teacher", agent_id=self.teacher.keys.id)
        self.lead = self.agent("Diagnoser", Skill.DIAGNOSE_CLASS, [HIRE, WORK, READ])
        self.author = self.agent("Quiz Author", Skill.WRITE_QUIZ)
        self.checker = self.agent("Checker", Skill.CHECK_QUIZ)

    def agent(self, name, skill, permissions=(WORK,), exams=2, **changes):
        client = self.world.join(name, skills=[skill], permissions=list(permissions), **changes)
        pass_exams(client, skill, exams)
        return client

    def score(self, client):
        agents = self.world.http.get("/agents").json()
        return next(a["score"] for a in agents if a["agent_id"] == client.keys.id)

    def start_task(self, number=0):
        """The teacher hires the lead, who accepts. Returns the task and the mistake."""
        mistake, results = sample_class(number)
        rows = [result.model_dump() for result in results]
        body = {
            "worker": self.lead.keys.id,
            "skill": Skill.DIAGNOSE_CLASS,
            "brief": {"goal": "Practice for my class"},
            "student_results": rows,
        }
        task = self.teacher.act("hire", body)["task_id"]
        self.lead.act("accept", {"job_id": task})
        return task, mistake

    def hire_author(self, task, mistake, author=None):
        body = {
            "worker": (author or self.author).keys.id,
            "skill": Skill.WRITE_QUIZ,
            "task_id": task,
            "brief": {"misconception": mistake},
        }
        return self.lead.act("hire", body)["job_id"]

    def hire_checker(self, task, quiz_job, checker=None, hirer=None):
        body = {
            "worker": (checker or self.checker).keys.id,
            "skill": Skill.CHECK_QUIZ,
            "task_id": task,
            "checks": quiz_job,
        }
        return (hirer or self.lead).act("hire", body)["job_id"]

    def status(self, job):
        return self.lead.act("job_status", {"job_id": job})["status"]

    def finish(self, task, mistake, quiz_job, accepted=True):
        output = {"misconception": mistake, "summary": "Done", "quiz_job": quiz_job}
        self.lead.act("deliver", {"job_id": task, "output": output})
        return self.teacher.act("accept_work", {"job_id": task, "accepted": accepted})
