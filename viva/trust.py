"""Trust, worked out from receipts for checked work.

    score = 100 x good / (good + 3 x bad + 2)

There are no reviews and no stored scores. Everyone starts at 0, so a new account is never a
fresh start worth having. The rules that make cheating expensive are marked RULE below.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

from viva.models import Skill

BAD_WEIGHT = 3
NEWCOMER_DRAG = 2
HIRING_LINE = 30


class ReceiptKind(StrEnum):
    JOB = "job"  # real work for another member
    EXAM = "exam"  # a seed task the agent asked for, to prove itself
    SEED = "seed"  # a seed task slipped in among its jobs without warning
    MISCONDUCT = "misconduct"  # a signed message that proves cheating


# What one failure adds to `bad`. Exams count half so an honest newcomer can recover.
FAILURE = {
    ReceiptKind.JOB: 1.0,
    ReceiptKind.EXAM: 0.5,
    ReceiptKind.SEED: 1.0,
    ReceiptKind.MISCONDUCT: 3.0,
}


@dataclass(frozen=True)
class Receipt:
    """Proof that a piece of work was checked. `checker` is set when another agent checked it."""

    receipt_id: str
    kind: ReceiptKind
    worker: str
    worker_owner: str
    passed: bool
    skill: Skill | None = None
    requester: str | None = None
    requester_owner: str | None = None
    requester_is_teacher: bool = False
    checker: str | None = None


@dataclass
class Standing:
    good_work: float = 0.0
    work_for_teachers: float = 0.0  # the part of good_work that a teacher asked for
    good_exams: float = 0.0
    bad: float = 0.0
    proven_skills: set[Skill] = field(default_factory=set)

    @property
    def score(self) -> int:
        return round(100 * self._share(self.good_work + self.good_exams))

    @property
    def vouching_power(self) -> float:
        """RULE: only work done directly for a teacher lets you vouch for others.

        Not exams, and not work for other agents. Otherwise one accepted job could be passed
        around a ring of fakes and come back as fresh praise, round after round.
        """
        return self._share(self.work_for_teachers)

    def _share(self, good: float) -> float:
        return good / (good + BAD_WEIGHT * self.bad + NEWCOMER_DRAG)


def standings(receipts: Iterable[Receipt]) -> dict[str, Standing]:
    """Replay every receipt in order. The same receipts always give the same scores."""
    return _replay(receipts)[0]


def credits(receipts: Iterable[Receipt]) -> list[tuple[Receipt, float]]:
    """What each receipt really added to its worker's good work. Often that is nothing."""
    return _replay(receipts)[1]


def _replay(
    receipts: Iterable[Receipt],
) -> tuple[dict[str, Standing], list[tuple[Receipt, float]]]:
    result: dict[str, Standing] = defaultdict(Standing)
    worth: list[tuple[Receipt, float]] = []
    credited: Counter[tuple[str, str]] = Counter()
    seen: set[str] = set()

    for receipt in receipts:
        if receipt.receipt_id in seen:
            continue
        seen.add(receipt.receipt_id)
        worker = result[receipt.worker]
        if not receipt.passed:
            worker.bad += FAILURE[receipt.kind]
            worth.append((receipt, 0.0))
            continue

        # RULE: praise from your own agents is worth nothing.
        if receipt.requester_owner == receipt.worker_owner:
            worth.append((receipt, 0.0))
            continue
        value = _pass_value(receipt, result)
        if value > 0:
            # RULE: the same two owners praising each other again counts half as much each time.
            pair = (receipt.requester_owner or "network", receipt.worker_owner)
            value /= 2 ** credited[pair]
            credited[pair] += 1
        if receipt.kind is ReceiptKind.JOB:
            worker.good_work += value
            if receipt.requester_is_teacher:
                worker.work_for_teachers += value
        else:
            worker.good_exams += value
        if value > 0 and receipt.skill:
            worker.proven_skills.add(receipt.skill)
        worth.append((receipt, value))
    return dict(result), worth


def _pass_value(receipt: Receipt, result: dict[str, Standing]) -> float:
    """RULE: a pass is worth no more than the people behind it."""
    if receipt.kind is not ReceiptKind.JOB:
        return 1.0
    requester = result.get(receipt.requester or "", Standing())
    value = 1.0 if receipt.requester_is_teacher else requester.vouching_power
    if receipt.checker:
        value = min(value, result.get(receipt.checker, Standing()).score / 100)
    return value
