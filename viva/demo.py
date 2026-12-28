"""The main demo: a teacher asks for help, and three agents do the rest."""

import sys
from datetime import datetime
from pathlib import Path

from viva.agents.roster import BOASTER, CLASSROOM, load_keys
from viva.audit import audit
from viva.client import HubClient
from viva.launch import LocalNetwork
from viva.models import StudentAnswer
from viva.samples import sample_class
from viva.teacher import Desk
from viva.timeline import describe


class Narrator:
    """Prints new log entries as they happen."""

    def __init__(self, network: LocalNetwork):
        self.network = network
        self.seen = 0

    def catch_up(self) -> None:
        events = self.network.operator.events(after=self.seen)
        names = self.network.operator.names() if events else {}
        for event in events:
            self.seen = event.seq
            clock = datetime.fromtimestamp(event.at / 1000).strftime("%H:%M:%S")
            print(f"{clock}  {describe(event, names)}")
            if event.why:
                print(f"          why: {event.why}")
            for candidate in event.data.get("ranking", []):
                mark = "+" if candidate["eligible"] else "-"
                print(f"          {mark} {candidate['name']}: {candidate['reason']}")
        sys.stdout.flush()


def demo(home: Path, results: list[StudentAnswer] | None, class_number: int) -> int:
    results = results or sample_class(class_number)[1]
    students = len({result.student for result in results})
    print(f"Starting a hub and {len(CLASSROOM)} agents. Logs and keys: {home}\n")
    with LocalNetwork(home, CLASSROOM) as network:
        narrator = Narrator(network)
        keys, owner = load_keys(home, "boaster")
        HubClient(network.operator.http, keys).register(BOASTER.join_as(keys, owner))
        desk = Desk(network.join_teacher())
        network.wait_until_ready(narrator.catch_up)

        before = {agent["name"]: agent["score"] for agent in network.operator.agents()}
        print(f"\nThe teacher posts results for {students} made-up students\n")
        work = desk.run_task(results, narrator.catch_up)
        narrator.catch_up()
        if work is None:
            print("\nThe task was not completed.")
            return 1

        print(f"\nWhat the class gets wrong\n  {work.diagnosis.summary}\n\n{work.quiz.title}")
        for number, question in enumerate(work.quiz.questions, start=1):
            flag = "   <- the checker finds this confusing" if number in work.unclear else ""
            print(f"  {number}. {question.text}   [{question.answer}]{flag}")
        print("\nTrust, before and after")
        for agent in network.operator.agents():
            if agent["skills"]:
                print(f"  {agent['name']:<16} {before[agent['name']]:>3} -> {agent['score']}")
        problems = audit(network.operator.events())
        print("\nRecord check: " + ("; ".join(problems) or "sound"))
        return 1 if problems else 0
