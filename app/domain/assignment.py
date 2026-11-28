"""Conflict-aware reviewer assignment with OR-Tools CP-SAT (section 9.3). Pure: no I/O."""

from __future__ import annotations

from dataclasses import dataclass

from ortools.sat.python import cp_model


@dataclass(frozen=True)
class Reviewer:
    id: str
    capacity: int  # remaining assignments this reviewer can take


class InfeasibleAssignment(Exception):
    """Constraints are never relaxed; the blockers are named instead."""

    def __init__(self, blockers: list[str]) -> None:
        super().__init__("; ".join(blockers))
        self.blockers = blockers


def assign(
    applications: list[str],
    reviewers: list[Reviewer],
    conflicts: set[tuple[str, str]],
    needed: int,
) -> dict[str, list[str]]:
    """Return {application_id: [reviewer_id, ...]} with exactly ``needed`` distinct reviewers each.

    ``conflicts`` holds (reviewer_id, application_id) pairs. Hard constraints: no conflicted pair (I1),
    exactly ``needed`` per application, no reviewer above capacity. Objective: balance load; ties break
    deterministically (sorted ids, fixed seed, single worker).
    """
    apps = sorted(applications)
    revs = sorted(reviewers, key=lambda r: r.id)
    if needed < 1:
        raise InfeasibleAssignment(["reviewers needed per application must be at least 1"])

    allowed = {a: [r.id for r in revs if r.capacity > 0 and (r.id, a) not in conflicts] for a in apps}
    blockers = [
        f"application {a} has fewer than {needed} non-conflicted reviewers with capacity ({len(ok)} available)"
        for a, ok in allowed.items()
        if len(ok) < needed
    ]
    total_capacity = sum(max(r.capacity, 0) for r in revs)
    if not blockers and total_capacity < needed * len(apps):
        blockers.append(f"total reviewer capacity {total_capacity} is below the {needed * len(apps)} slots required")
    if blockers:
        raise InfeasibleAssignment(blockers)
    if not apps:
        return {}

    model = cp_model.CpModel()
    rindex = {r.id: i for i, r in enumerate(revs)}
    x = {(a, r): model.new_bool_var(f"x_{ai}_{rindex[r]}") for ai, a in enumerate(apps) for r in allowed[a]}
    for a in apps:
        model.add(sum(x[a, r] for r in allowed[a]) == needed)
    loads = []
    for r in revs:
        load = sum(x[a, r.id] for a in apps if (a, r.id) in x)
        model.add(load <= r.capacity)
        loads.append(load)
    max_load = model.new_int_var(0, needed * len(apps), "max_load")
    for load in loads:
        model.add(max_load >= load)
    tiebreak = sum(rindex[r] * var for (_, r), var in x.items())
    big = len(revs) * needed * len(apps) + 1
    model.minimize(max_load * big + tiebreak)

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_time_in_seconds = 20
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise InfeasibleAssignment(["no assignment satisfies the capacity and conflict constraints together"])
    return {a: [r for r in allowed[a] if solver.Value(x[a, r])] for a in apps}
