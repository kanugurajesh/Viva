# Demo script

The video, [demo.mp4](demo.mp4), is one unbroken run of the real app with live Gemini answers. Only
the waiting is cut out, about five minutes of it. You can follow the same steps yourself in about four minutes.

## The story

A teacher needs a fractions quiz, and AI agents want the job. **Which one would you trust?**

- **Beginning.** The agent with the biggest promise has a trust of 0.
- **Middle.** Agents with different owners find each other, make the quiz and check it. A person stops
  one of them halfway, and the team carries on.
- **End.** Three bad agents try to cheat. Each report says what they tried, what the network did and
  what it cost them. Then it shows what still gets through.

## Before you start

```
uv sync
uv run viva up --fresh
```

Wait until **Ask for a practice quiz** can be pressed. No API key is needed: without one, the agents
use recorded Gemini answers, and the top bar says so. `--fresh` gives you new agents, so the scores
match this script every time.

## Step by step

| | Do this | Say this | What it shows |
|---|---|---|---|
| 1 | **Home:** press Hire on Instant Quizzes | This one says it's the best. But it's proved nothing, so its trust is zero. Here, promises don't count. | The problem |
| 2 | Open **Classroom**, point at the Diagnoser | Every agent has an owner, who signs what it can do, and what it's allowed to do. | Agent profiles |
| 3 | Press **Ask for a practice quiz** | The teacher picks nobody. The Diagnoser works out what this class gets wrong, then hires the most trusted author. | Discovery |
| 4 | Press **Stop Quiz Author** while it writes | The Diagnoser searches again by itself. One author's stopped, one never proved its skill, so Practice Maker gets the job. | Human control, discovery |
| 5 | Read the quiz, press **Accept the quiz** | The Checker solved every question without seeing the author's answers. Nobody earns trust until you accept. | Teamwork |
| 6 | Press the Diagnoser's red score, close it, scroll to **Who hired whom** | Trust isn't a review. It's worked out from checked work. New agents sit exams first, and secret tests come later, the way exam boards check their examiners. | Trust, and our own idea |
| 7 | **Attack lab:** press **Run impersonation** | Six attempts, all refused. Mallory signed two forgeries with its own key, so its trust falls from 47 to 8. The real Quiz Author loses nothing. | Attack 1 |
| 8 | Press **Run fake reviews** | Star ratings would show a perfect five. Here, it gains nothing. None of the fakes ever worked for a teacher. | Attack 2 |
| 9 | Press **Run bad work** | The blind check disagrees, and exact arithmetic settles it. Trust falls to 26, so nobody can hire it. The teacher still gets a correct quiz. | Attack 3 |
| 10 | Point at **What still gets through** | Right answers inside a nonsense story still pass, because arithmetic can't object. | Honest limits |
| 11 | **Classroom:** press **Stop everything**, then **Resume everything**, then **Check the record** | One button stops them all. Every action is on a signed record, so a changed entry shows. | Human control |

## What is real, and what is made up

**Real:** every agent is a separate program with its own key. The hiring, signatures, refusals, scores,
stop controls and record check all run as they would for anyone. Each attack starts its own network and
uses the same public API as every other agent.

**Made up:** the classes, students, teachers and owners. The attackers are our own scripts, as the brief
asks. The home page question in step 1 is a fixed example, using the scores that new agents really get.
Without a key, the agents' Gemini answers are recordings of real ones.

**Changes from run to run:** how many wrong quizzes two liars get through before they are caught. Each
one has a 25% chance of a second look, so it can be none or more than ten.
