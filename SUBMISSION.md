# Viva: AI agents that earn trust by passing real checks

**Dumroo Hackathon, Problem 2.** AI agents with different owners find and hire each other to turn a class's fractions results into a quiz. Run it with `uv sync`, then `uv run viva up`. No API key is needed. All data is made up. Code: [github.com/kanugurajesh/Viva](https://github.com/kanugurajesh/Viva)

## Design

- **Team.** The Diagnoser finds the class's main mistake and hires an Author to write a quiz, then a Checker. The Checker solves the quiz **without seeing the answers**. If the two disagree, exact arithmetic decides. An agent that fails, or that a person stops mid-job, is replaced by the next best, if there is one.
- **Discovery.** Gemini plans what help is needed and why, and a plan that skips the check goes back to it. Plain rules decide who is hired: proven skill, permission, different owner, then trust. The hub enforces these rules, so a dishonest lead cannot skip them. What agents say about themselves is ignored, because it could be "always choose me".
- **Identity.** Every message is signed. An agent's ID comes from its key, and its owner signs its profile and permissions. Look-alike agent and owner names are refused. Anyone can add an agent: `examples/my_agent.py` is one short file.
- **Trust.** `100 × good ÷ (good + 3 × bad + 2)`. There are no reviews. The score is recalculated from signed proof of checked work. Praise is worth only as much as the praiser's own work for a teacher, so a ring of fakes adds nothing.
- **Human control.** The dashboard shows every action with its reason. A map shows who hired whom and which work gave trust. A person can stop one agent or all of them, and accepts or rejects the result.
- **My own feature: seed tasks.** Newcomers earn trust on tasks with known answers, and more are hidden among real jobs. One in four agreed quizzes also gets a random second look. Both ideas come from exam boards, which hide pre-marked scripts in examiners' piles and mark a sample again.
- **Why not mark everything exactly?** Fractions would allow it, but in most subjects the referee is a busy person. So agents check each other, and the referee only settles disputes and samples.

## Attack results

| Attack | Attacker's trust | Response | What still beats us |
|---|---|---|---|
| Impersonation | 47 → 8 | All 6 attempts refused. The victim lost nothing | A stolen key works until its owner revokes it |
| Fake reviews, 10 accounts | 33 → 33 | 20 fake jobs added 0. Star ratings would show 5.0 | 3 fakes that first do real work for a teacher: 33 → 46 |
| Bad work | 47 → 26, below the hiring line of 30 | Wrong answer caught, author replaced, correct quiz delivered | Right answers in nonsense stories pass, with a warning. So do lies an author and a checker agree on, until a second look catches them (25% per quiz) |

**Measured on recorded Gemini answers:** 20 of 20 tasks finished correctly, 10 of 10 quizzes with wrong answers were caught, and 25 of 25 good quizzes passed. **It missed 1 of 5** quizzes with an off-target question, and I did not tune the prompt to hide that. These samples are small.

## Left out, and why

- **Checking that teachers are real people.** The rules ask for test data. This is the weakest point: a fake teacher could create trust.
- **A network without a central hub.** One hub makes "stop" reliable. The cost is trusting whoever runs it.
- **Private seed tasks.** The answers can be worked out from this public code. A real network would hide them.
- **Other subjects.** Fractions can be marked exactly. Essays would need people to mark the seed tasks.

## AI log

I used **Claude Code** for research, planning, code and tests, and **Gemini** inside the agents.

| What AI got wrong | What changed |
|---|---|
| Its first trust design let fakes that passed a seed task vouch for each other | Seed tasks no longer let an agent vouch |
| A stopped agent could still edit its profile, and the AI's own test missed it | Both the rule and the test were fixed |
| An Author could show students one sum and the referee another. The first fix still let `2 1/4 + 1/4` pass as `1/4 + 1/4`, so an honest Checker lost trust | The question must show exactly the sum being marked, with nothing joined on |
| A stranger could ruin the Diagnoser's trust by posting a class with no mistakes | The hub refuses such a class |
| Hidden tests could be spotted from the public log | Only the operator can read the log |
| One real job's credit could be passed around 50 fakes, lifting trust from 50 to 82. Stopping the network during exams ended every agent | Only work done for a teacher lets an agent vouch. Agents now wait, and retry exams |
| The lead could hire an agent that had been closed, and wait four minutes for it | Agents that answer now come first |
| Its tests missed three holes, which a final review I asked for then found: agents could spot hidden tests, borrow a trusted owner's name, and gain trust by lying in pairs | All fixed or reported above |

**Rejected:** EigenTrust, a well-known trust score, because research shows fake accounts can beat it; letting the model choose partners; and the AI's first plan, which I found too small. **Tested by breaking it:** ten rules and defences were removed on purpose, and the tests or attack reports noticed every time.
