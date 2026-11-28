from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.domain.allocation import Candidate, allocate


def cands(case):
    return [Candidate(c["application_id"], Decimal(str(c["mean_score"])), Decimal(c["requested"]), c["submitted_at"])
            for c in case["candidates"]]


def test_fixture_cases(data):
    for name, case in data["allocation_cases"].items():
        plan = allocate(cands(case), Decimal(case["budget"]), case["policy"])
        awarded = [i.application_id for i in plan.items if i.funded]
        assert awarded == case["expected_awarded"], name
        assert str(plan.total) == case["expected_total"], name


def test_budget_fits_exactly_uses_all_of_it(data):
    case = data["allocation_cases"]["budget_fits_exactly"]
    assert allocate(cands(case), Decimal(case["budget"]), case["policy"]).total == Decimal(case["budget"])


def test_policies_differ_on_unfit_candidate():
    c = [Candidate("a", Decimal(9), Decimal("60"), "t1"), Candidate("b", Decimal(8), Decimal("50"), "t2"),
         Candidate("c", Decimal(7), Decimal("30"), "t3")]
    stop = allocate(c, Decimal("100"), "stop_at_first_unfit")
    skip = allocate(c, Decimal("100"), "skip_unfit")
    assert [i.application_id for i in stop.items if i.funded] == ["a"]
    assert [i.application_id for i in skip.items if i.funded] == ["a", "c"]
    assert stop.items[1].outcome == "unfit" and stop.items[2].outcome == "stopped"


def test_cap_and_reason_fields():
    p = allocate([Candidate("a", Decimal(9), Decimal("500"), "t")], Decimal("1000"), "skip_unfit", Decimal("200"))
    item = p.items[0]
    assert item.amount == Decimal("200.00") and item.outcome == "capped"
    assert item.remaining_budget_before == Decimal("1000.00") and item.to_json()["rank"] == 1


def test_ties_break_by_submission_then_id():
    c = [Candidate("z", Decimal(8), Decimal(1), "2026-02-02"), Candidate("a", Decimal(8), Decimal(1), "2026-02-02"),
         Candidate("m", Decimal(8), Decimal(1), "2026-02-01")]
    assert [i.application_id for i in allocate(c, Decimal(10), "skip_unfit").items] == ["m", "a", "z"]


@settings(max_examples=200, deadline=None)
@given(
    budget=st.decimals(min_value=0, max_value=10**7, places=2),
    reqs=st.lists(st.tuples(st.integers(0, 100), st.decimals(min_value=0, max_value=10**6, places=2)), max_size=30),
    policy=st.sampled_from(["stop_at_first_unfit", "skip_unfit"]),
    cap=st.one_of(st.none(), st.decimals(min_value=1, max_value=10**6, places=2)),
)
def test_allocation_never_exceeds_budget(budget, reqs, policy, cap):
    c = [Candidate(f"a{i:03}", Decimal(score), req, f"2026-01-{(i % 27) + 1:02}") for i, (score, req) in enumerate(reqs)]
    plan = allocate(c, budget, policy, cap)
    assert plan.total <= budget
    assert plan.total == sum((i.amount for i in plan.items), Decimal("0.00"))
    assert all(i.amount <= (cap or i.amount) for i in plan.items)
