"""Race conditions (CLAUDE.md 15.2): concurrent writers must never produce duplicate or over-budget state."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from helpers import Flow, run_pending_jobs
from sqlalchemy import text

from app.db import tenant_ctx


def _race(fn, args_list):
    barrier = threading.Barrier(len(args_list))

    def run(arg):
        barrier.wait()
        return fn(arg)

    with ThreadPoolExecutor(len(args_list)) as pool:
        return list(pool.map(run, args_list))


def _count(world, sql: str) -> int:
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        return ctx.conn.execute(text(sql)).scalar()


def test_concurrent_requests_with_one_idempotency_key_create_one_job(client, world):
    f = Flow(client, world)
    app = f.submit()
    body = {"application_id": app["id"], "rule_version": "TEST-v1"}
    h = {**f.committee, "Idempotency-Key": "race-key"}
    rs = _race(lambda _: client.post("/api/v1/p40/eligibility-checks", json=body, headers=h), range(6))
    assert {r.status_code for r in rs} == {202}
    assert len({r.json()["check_id"] for r in rs}) == 1
    assert _count(world, "SELECT count(*) FROM jobs WHERE kind = 'eligibility_check'") == 1
    assert _count(world, "SELECT count(*) FROM outbox o JOIN jobs j ON j.id = o.job_id"
                  " WHERE j.kind = 'eligibility_check'") == 1


def test_a_reviewer_submitting_scores_twice_at_once_gets_one_review(client, world):
    f = Flow(client, world, reviewers=3)
    app = f.submit()
    assert f.check_eligibility(app["id"]) == "succeeded"
    r = f.assign(app["id"])
    idx = f.reviewer_index(r.json()["assignments"][0]["reviewer_id"])
    codes = sorted(x.status_code for x in _race(lambda _: f.score(idx, app["id"]), range(4)))
    assert codes == [201, 409, 409, 409]
    assert _count(world, "SELECT count(*) FROM reviews") == 1


def test_concurrent_assignment_requests_never_assign_more_than_n(client, world):
    f = Flow(client, world, reviewers=5)
    app = f.submit()
    assert f.check_eligibility(app["id"]) == "succeeded"
    codes = [x.status_code for x in _race(lambda _: f.assign(app["id"]), range(4))]
    assert codes.count(200) >= 1 and set(codes) <= {200, 409}
    assert _count(world, "SELECT count(*) FROM reviewer_assignments") == 2


def test_many_committee_members_approving_one_plan_at_once_yield_exactly_one_approval(client, world):
    f = Flow(client, world, reviewers=3, budget="10000.00")
    f.reviewed_application(requested="10000.00", scores={"academic": 9, "need": 9, "statement": 9})
    f.reviewed_application(requested="10000.00", scores={"academic": 5, "need": 5, "statement": 5})
    plan = f.snapshot_and_plan()["plan_id"]
    version = client.get(f"/api/v1/award-plans/{plan}", headers=f.committee).json()["version"]
    heads = [f.committee, f.committee2, f.committee, f.committee2]
    codes = sorted(_race(lambda h: client.post(f"/api/v1/award-plans/{plan}/approve",
                                              json={"expected_version": version}, headers=h).status_code, heads))
    assert codes == [200, 409, 409, 409]
    assert _count(world, "SELECT coalesce(sum(amount), 0) FROM awards WHERE status = 'approved'") <= 10000
    assert _count(world, "SELECT count(*) FROM decisions") == 2  # one signed decision per application, not per attempt


def test_a_job_delivered_to_two_workers_at_once_applies_once(client, world):
    from app.services.jobs import dispatch_outbox, run_job

    f = Flow(client, world, reviewers=3)
    f.reviewed_application()
    snap = client.post(f"/api/v1/scholarships/{f.sid}/scores-snapshots", headers=f.committee).json()["snapshot_id"]
    r = client.post("/api/v1/p40/award-plans", json={"scholarship_id": f.sid, "reviewed_scores_snapshot": snap},
                    headers=f.committee)
    sent: list[dict[str, str]] = []
    dispatch_outbox(sent.append)
    job = next(p for p in sent if p["job_id"] == r.json()["job_id"])
    _race(lambda _: run_job(uuid.UUID(job["tenant_id"]), uuid.UUID(job["job_id"])), range(3))
    run_pending_jobs()
    plans = client.get(f"/api/v1/scholarships/{f.sid}/award-plans", headers=f.committee).json()
    assert len(plans) == 1
    assert _count(world, "SELECT count(*) FROM awards") == _count(world, "SELECT count(DISTINCT application_id) FROM awards")
