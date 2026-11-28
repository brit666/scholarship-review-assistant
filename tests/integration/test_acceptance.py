"""The three release-gate acceptance scenarios (CLAUDE.md section 15.1), at every layer they must hold."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from helpers import Flow
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import tenant_ctx

# ---------------------------------------------------------------- A1: conflicted reviewer


def _assigned_flow(client, world):
    f = Flow(client, world, reviewers=3)
    app = f.submit()
    assert f.check_eligibility(app["id"]) == "succeeded"
    return f, app


def test_a1_assignment_never_picks_a_conflicted_reviewer(client, world):
    f, app = _assigned_flow(client, world)
    r = client.post("/api/v1/conflicts", json={"reviewer_id": str(f.reviewer_ids[0]), "application_id": app["id"],
                                               "reason": "relative"}, headers=f.admin)
    assert r.status_code == 201, r.text
    r = f.assign(app["id"])
    assert r.status_code == 200, r.text
    assigned = {a["reviewer_id"] for a in r.json()["assignments"]}
    assert str(f.reviewer_ids[0]) not in assigned and len(assigned) == 2


def test_a1_conflict_by_applicant_ref_also_blocks(client, world):
    f, app = _assigned_flow(client, world)
    ref = str(app["applicant"]["id"])
    client.post("/api/v1/conflicts", json={"reviewer_id": str(f.reviewer_ids[1]), "applicant_ref": ref, "reason": "x"},
                headers=f.committee)
    assigned = {a["reviewer_id"] for a in f.assign(app["id"]).json()["assignments"]}
    assert str(f.reviewer_ids[1]) not in assigned


def test_a1_api_rejects_scoring_by_conflicted_reviewer(client, world):
    f, app = _assigned_flow(client, world)
    a = f.assign(app["id"]).json()["assignments"]
    victim = f.reviewer_index(a[0]["reviewer_id"])
    # the conflict is declared AFTER assignment: scoring must still be refused
    client.post("/api/v1/conflicts", json={"reviewer_id": a[0]["reviewer_id"], "application_id": app["id"],
                                           "reason": "late disclosure"}, headers=f.admin)
    r = f.score(victim, app["id"])
    assert r.status_code == 409 and r.json()["error"] == "conflict_of_interest"
    assert f.score(f.reviewer_index(a[1]["reviewer_id"]), app["id"]).status_code == 201  # the others are unaffected


def test_a1_service_layer_rejects(client, world):
    from app.services import applications

    f, app = _assigned_flow(client, world)
    a = f.assign(app["id"]).json()["assignments"]
    rid = uuid.UUID(a[0]["reviewer_id"])
    client.post("/api/v1/conflicts", json={"reviewer_id": str(rid), "application_id": app["id"], "reason": "x"},
                headers=f.admin)
    from app.errors import ConflictOfInterest

    with tenant_ctx(world.tenant_id, rid, "reviewer") as ctx:
        with pytest.raises(ConflictOfInterest):
            applications.submit_scores(ctx, uuid.UUID(app["id"]), {"academic": 5, "need": 5, "statement": 5})


def test_a1_database_trigger_rejects_even_with_raw_sql(client, world, db_urls):
    """Bypass API and service entirely: the DB itself refuses both an assignment and a review."""
    f, app = _assigned_flow(client, world)
    a = f.assign(app["id"]).json()["assignments"]
    conflicted, other = a[0]["reviewer_id"], a[1]["reviewer_id"]
    client.post("/api/v1/conflicts", json={"reviewer_id": conflicted, "application_id": app["id"], "reason": "x"},
                headers=f.admin)
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        with pytest.raises(Exception) as e:  # review for the conflicted, assigned reviewer
            ctx.conn.execute(text(
                "INSERT INTO reviews (tenant_id, application_id, reviewer_id, scores, weighted_total, rule_version)"
                " VALUES (:t, :a, :r, '{}', 1, 'v')"), {"t": world.tenant_id, "a": app["id"], "r": conflicted})
        assert "CONFLICT_OF_INTEREST" in str(e.value)
    # a brand-new assignment of a reviewer conflicted with the applicant (by applicant_ref)
    third = [str(x) for x in f.reviewer_ids if str(x) not in (conflicted, other)][0]
    client.post("/api/v1/conflicts", json={"reviewer_id": third, "applicant_ref": str(app["applicant"]["id"]),
                                           "reason": "x"}, headers=f.admin)
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        with pytest.raises(Exception) as e2:
            ctx.conn.execute(text("INSERT INTO reviewer_assignments (tenant_id, application_id, reviewer_id)"
                                  " VALUES (:t, :a, :r)"), {"t": world.tenant_id, "a": app["id"], "r": third})
        assert "CONFLICT_OF_INTEREST" in str(e2.value)


def test_a1_trigger_sqlstate_is_ck001(client, world, owner_engine):
    f, app = _assigned_flow(client, world)
    client.post("/api/v1/conflicts", json={"reviewer_id": str(f.reviewer_ids[2]), "application_id": app["id"],
                                           "reason": "x"}, headers=f.admin)
    with pytest.raises(DBAPIError) as e:
        with owner_engine.begin() as c:  # even the superuser owner cannot get around the trigger
            c.execute(text("INSERT INTO reviewer_assignments (tenant_id, application_id, reviewer_id)"
                           " VALUES (:t, :a, :r)"), {"t": world.tenant_id, "a": app["id"], "r": f.reviewer_ids[2]})
    assert e.value.orig.sqlstate == "CK001"


def test_a1_infeasible_assignment_names_the_blocker_and_changes_nothing(client, world):
    f, app = _assigned_flow(client, world)  # 3 reviewers
    for rid in f.reviewer_ids[:2]:
        client.post("/api/v1/conflicts", json={"reviewer_id": str(rid), "application_id": app["id"], "reason": "x"},
                    headers=f.admin)
    r = f.assign(app["id"])
    assert r.status_code == 409 and r.json()["blockers"]
    assert app["id"] in r.json()["blockers"][0]
    status = client.get(f"/api/v1/applications/{app['id']}", headers=f.committee).json()["status"]
    assert status == "eligible"


# ---------------------------------------------------------------- A2: budget


def _plan_flow(client, world, budget, n=3, requested="10000.00", **kw):
    f = Flow(client, world, reviewers=3, budget=budget, **kw)
    ids = [f.reviewed_application(requested=requested, scores={"academic": 9 - i, "need": 9 - i, "statement": 9 - i})
           for i in range(n)]
    plan = f.snapshot_and_plan()
    return f, ids, plan


def test_a2_budget_fits_exactly(client, world):
    f, ids, plan = _plan_flow(client, world, "30000.00")
    assert plan["job"]["state"] == "succeeded", plan
    assert f.approve_plan(plan["plan_id"]).status_code == 200
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        total = ctx.conn.execute(text("SELECT sum(amount) FROM awards WHERE status = 'approved'")).scalar()
    assert str(total) == "30000.00"


def test_a2_budget_fits_all_but_one(client, world):
    f, ids, plan = _plan_flow(client, world, "29999.99")
    p = client.get(f"/api/v1/award-plans/{plan['plan_id']}", headers=f.committee).json()
    assert p["total"] == "20000.00" and [i["outcome"] for i in p["items"]] == ["funded", "funded", "unfit"]
    assert f.approve_plan(plan["plan_id"]).status_code == 200
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        total = ctx.conn.execute(text("SELECT sum(amount) FROM awards WHERE status = 'approved'")).scalar()
        budget = ctx.conn.execute(text("SELECT budget FROM scholarships")).scalar()
    assert total <= budget and str(total) == "20000.00"


def test_a2_concurrent_approvals_second_gets_409(client, world):
    f, ids, plan = _plan_flow(client, world, "30000.00")
    version = client.get(f"/api/v1/award-plans/{plan['plan_id']}", headers=f.committee).json()["version"]
    barrier = threading.Barrier(2)

    def approve(headers):
        barrier.wait()
        return client.post(f"/api/v1/award-plans/{plan['plan_id']}/approve", json={"expected_version": version},
                           headers=headers).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(approve, [f.committee, f.committee2]))
    assert codes == [200, 409]
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        assert ctx.conn.execute(text("SELECT count(*) FROM awards WHERE status = 'approved'")).scalar() == 3
        assert ctx.conn.execute(text("SELECT count(*) FROM decisions")).scalar() == 3


def test_a2_database_trigger_enforces_budget_under_concurrent_raw_inserts(client, world, owner_engine):
    """No service in the way: many concurrent approved-award inserts; the trigger + row lock keep the sum <= budget."""
    f, ids, plan = _plan_flow(client, world, "25000.00", n=3, requested="10000.00")
    # plan holds 2 funded awards (10000 each, third unfit under stop_at_first_unfit).
    with owner_engine.begin() as c:
        c.execute(text("DELETE FROM awards"))  # test harness only (owner role); app role has no DELETE
        sch = c.execute(text("SELECT id FROM scholarships")).scalar()
        plan_id = c.execute(text("SELECT id FROM award_plans")).scalar()
        snap = c.execute(text("SELECT id FROM scores_snapshots")).scalar()
        approver = c.execute(text("SELECT id FROM users WHERE role = 'committee' LIMIT 1")).scalar()
    results = []

    def insert_one(app_id):
        try:
            with owner_engine.begin() as c:
                c.execute(text(
                    "INSERT INTO awards (tenant_id, scholarship_id, application_id, amount, status, approved_by,"
                    " approved_version, plan_id, reason, rule_version, scores_snapshot_id) VALUES"
                    " (:t, :s, :a, 10000, 'approved', :u, 1, :p, '{}', 'v', :snap)"),
                    {"t": world.tenant_id, "s": sch, "a": app_id, "u": approver, "p": plan_id, "snap": snap})
            results.append("ok")
        except DBAPIError as exc:
            results.append(exc.orig.sqlstate)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(insert_one, ids))
    assert sorted(results) == ["CK002", "ok", "ok"]
    with owner_engine.begin() as c:
        assert c.execute(text("SELECT sum(amount) FROM awards WHERE status = 'approved'")).scalar() <= 25000


def test_a2_stale_plan_version_is_409_with_current_version(client, world):
    f, ids, plan = _plan_flow(client, world, "30000.00")
    r = client.post(f"/api/v1/award-plans/{plan['plan_id']}/approve", json={"expected_version": 99}, headers=f.committee)
    assert r.status_code == 409 and r.json()["current_version"] == 1


# ---------------------------------------------------------------- A3: rejected keeps everything


def test_a3_rejected_application_retains_reviews_decision_and_appeal(client, world, db_urls):
    f, ids, plan = _plan_flow(client, world, "10000.00", n=2)  # only the first can be funded
    assert f.approve_plan(plan["plan_id"]).status_code == 200
    rejected = next(i for i in ids if client.get(f"/api/v1/applications/{i}", headers=f.committee).json()["status"] == "rejected")
    owner = next(a for a in f.applicants if client.get(f"/api/v1/applications/{rejected}", headers=a["headers"]).status_code == 200)
    view = client.get(f"/api/v1/applications/{rejected}", headers=owner["headers"]).json()
    assert view["decision"]["decision"] == "reject" and "Not funded" in view["decision"]["reason"]
    r = client.post(f"/api/v1/applications/{rejected}/appeals",
                    json={"expected_version": view["version"], "evidence": {"note": "corrected transcript"}},
                    headers=owner["headers"])
    assert r.status_code == 201, r.text

    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        assert ctx.conn.execute(text("SELECT count(*) FROM reviews WHERE application_id = :a"), {"a": rejected}).scalar() == 2
        assert ctx.conn.execute(text("SELECT count(*) FROM appeals WHERE application_id = :a"), {"a": rejected}).scalar() == 1
        assert ctx.conn.execute(text("SELECT count(*) FROM decisions WHERE resource_id = :a"), {"a": rejected}).scalar() == 1
    appeals = client.get("/api/v1/appeals", headers=f.committee).json()
    assert appeals[0]["evidence"] == {"note": "corrected transcript"}


def test_a3_deletes_are_blocked_by_privileges_and_foreign_keys(client, world, owner_engine, db_urls):
    f, ids, plan = _plan_flow(client, world, "10000.00", n=2)
    f.approve_plan(plan["plan_id"])
    target = ids[0]
    # (a) the runtime role has no DELETE privilege at all
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        with pytest.raises(DBAPIError) as e:
            ctx.conn.execute(text("DELETE FROM reviews WHERE application_id = :a"), {"a": target})
        assert e.value.orig.sqlstate == "42501"
    # (b) even the owner cannot delete the application or its review (FK RESTRICT / immutability trigger)
    with pytest.raises(IntegrityError):
        with owner_engine.begin() as c:
            c.execute(text("DELETE FROM scholarship_applications WHERE id = :a"), {"a": target})
    with pytest.raises(DBAPIError) as e2:
        with owner_engine.begin() as c:
            c.execute(text("DELETE FROM reviews WHERE application_id = :a"), {"a": target})
    assert e2.value.orig.sqlstate == "CK003"
    with pytest.raises(DBAPIError):
        with owner_engine.begin() as c:
            c.execute(text("DELETE FROM decisions WHERE resource_id = :a"), {"a": target})

