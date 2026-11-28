import pytest

from app.domain.assignment import InfeasibleAssignment, Reviewer, assign

R = [Reviewer(f"r{i}", 5) for i in range(4)]


def test_exactly_n_distinct_reviewers_and_no_conflicted_pair():
    out = assign(["a1", "a2"], R, {("r0", "a1")}, 2)
    for revs in out.values():
        assert len(revs) == len(set(revs)) == 2
    assert "r0" not in out["a1"]


def test_never_assigns_a_conflicted_pair_even_when_it_forces_a_choice():
    out = assign(["a1", "a2", "a3"], R, {("r0", "a1"), ("r1", "a1")}, 2)
    assert set(out["a1"]) == {"r2", "r3"}


def test_capacity_respected_and_load_balanced():
    revs = [Reviewer("r0", 2), Reviewer("r1", 2), Reviewer("r2", 2)]
    out = assign(["a1", "a2", "a3"], revs, set(), 2)
    loads = {r.id: sum(r.id in v for v in out.values()) for r in revs}
    assert max(loads.values()) <= 2 and set(loads.values()) == {2}


def test_deterministic():
    runs = {str(assign([f"a{i}" for i in range(6)], R, {("r1", "a2")}, 2)) for _ in range(5)}
    assert len(runs) == 1


def test_infeasible_names_the_blocking_application():
    with pytest.raises(InfeasibleAssignment) as e:
        assign(["a1", "a2"], R, {("r0", "a2"), ("r1", "a2"), ("r2", "a2")}, 2)
    assert any("a2" in b and "fewer than 2" in b for b in e.value.blockers)


def test_infeasible_capacity_is_reported_not_relaxed():
    with pytest.raises(InfeasibleAssignment) as e:
        assign(["a1", "a2", "a3"], [Reviewer("r0", 1), Reviewer("r1", 1), Reviewer("r2", 1)], set(), 2)
    assert any("capacity" in b for b in e.value.blockers)
