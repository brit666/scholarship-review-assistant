"""Budget-bound award allocation (section 9.5). Pure, Decimal-only: money is never a float."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

Policy = Literal["stop_at_first_unfit", "skip_unfit"]
POLICIES: tuple[str, ...] = ("stop_at_first_unfit", "skip_unfit")
_CENT = Decimal("0.01")


@dataclass(frozen=True)
class Candidate:
    application_id: str
    mean_score: Decimal
    requested: Decimal
    submitted_at: str  # ISO timestamp; sorts lexicographically when all are UTC


@dataclass(frozen=True)
class PlanItem:
    application_id: str
    rank: int
    score: Decimal
    amount: Decimal  # 0 = not funded
    policy: str
    remaining_budget_before: Decimal
    outcome: str  # funded | capped | unfit | stopped | no_request

    @property
    def funded(self) -> bool:
        return self.amount > 0

    def to_json(self) -> dict[str, Any]:
        return {
            "application_id": self.application_id,
            "rank": self.rank,
            "score": str(self.score),
            "amount": str(self.amount),
            "outcome": self.outcome,
            "policy": self.policy,
            "remaining_budget_before": str(self.remaining_budget_before),
        }


@dataclass(frozen=True)
class AllocationPlan:
    items: list[PlanItem]
    total: Decimal
    budget: Decimal


def ranked(candidates: list[Candidate]) -> list[Candidate]:
    """Mean score descending; ties: earlier submission, then id."""
    return sorted(candidates, key=lambda c: (-c.mean_score, c.submitted_at, c.application_id))


def allocate(
    candidates: list[Candidate],
    budget: Decimal,
    policy: str,
    cap_per_award: Decimal | None = None,
) -> AllocationPlan:
    if policy not in POLICIES:
        raise ValueError(f"unknown allocation policy {policy!r}")
    if budget < 0:
        raise ValueError("budget must not be negative")
    remaining = budget.quantize(_CENT)
    stopped = False
    items: list[PlanItem] = []
    for rank, c in enumerate(ranked(candidates), start=1):
        want = c.requested.quantize(_CENT)
        capped = False
        if cap_per_award is not None and want > cap_per_award:
            want, capped = cap_per_award.quantize(_CENT), True
        before = remaining
        if want <= 0:
            outcome, amount = "no_request", Decimal("0.00")
        elif stopped:
            outcome, amount = "stopped", Decimal("0.00")
        elif want <= remaining:
            outcome, amount = ("capped" if capped else "funded"), want
            remaining -= want
        else:
            outcome, amount = "unfit", Decimal("0.00")
            if policy == "stop_at_first_unfit":
                stopped = True
        items.append(PlanItem(c.application_id, rank, c.mean_score, amount, policy, before, outcome))
    total = sum((i.amount for i in items), Decimal("0.00"))
    if total > budget:  # invariant I2 at the domain level; the DB trigger is the last line of defence
        raise RuntimeError("allocation exceeded the budget")
    return AllocationPlan(items=items, total=total, budget=budget)
