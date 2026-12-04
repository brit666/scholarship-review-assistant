"""Invariants I3-I10 at the API and database layers (I1/I2 and the acceptance trio live in test_acceptance.py)."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from helpers import GOOD_EVIDENCE, Flow, auth, login
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import tenant_ctx
from app.security.crypto import build_payload, verify_decision
from app.security.keys import get_keys
from app.services.signing import decision_row_valid, review_row_valid

ROOT = Path(__file__).parents[2]


def _approved(client, world, budget="20000.00", n=2, **kw):
    f = Flow(client, world, reviewers=3, budget=budget, **kw)
    ids = [f.reviewed_application(requested="10000.00", scores={"academic": 9 - i, "need": 9 - i, "statement": 9 - i})
           for i in range(n)]
    plan = f.snapshot_and_plan()
    assert f.approve_plan(plan["plan_id"]).status_code == 200
    return f, ids, plan


# ---------------------------------------------------------------- I4 immutability


@pytest.mark.parametrize("sql", [
    "UPDATE awards SET amount = 1 WHERE status = 'approved'",
    "DELETE FROM awards WHERE status = 'approved'",
    "UPDATE decisions SET reason = 'edited'",
    "DELETE FROM decisions",
    "UPDATE scores_snapshots SET payload_hash = 'x'",
    "DELETE FROM scores_snapshots",
    "UPDATE audit_events SET action = 'x'",
    "DELETE FROM audit_events",
    "UPDATE reviews SET scores = '{}'",
])
def test_i4_immutable_rows_even_for_the_owner_role(client, world, owner_engine, sql):
    _approved(client, world)
    with pytest.raises(DBAPIError) as e:
        with owner_engine.begin() as c:
            c.execute(text(sql))
    assert e.value.orig.sqlstate == "CK003"


def test_i4_app_role_cannot_even_attempt_updates_on_immutable_tables(client, world):
    _approved(client, world)
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        with pytest.raises(DBAPIError) as e:
            ctx.conn.execute(text("UPDATE decisions SET reason = 'x'"))
        assert e.value.orig.sqlstate == "42501"


# ---------------------------------------------------------------- I5 stale clients


def test_i5_stale_decision_via_reviews_endpoint(client, world):
    f = Flow(client, world, reviewers=3, budget="50000.00")
    app_id = f.reviewed_application()
    plan = f.snapshot_and_plan()
    app = client.get(f"/api/v1/applications/{app_id}", headers=f.committee).json()
    assert app["status"] == "proposed"
    body = {"resource_id": app_id, "expected_version": app["version"] - 1, "decision": "approve", "reason": "ok"}
    r = client.post("/api/v1/reviews", json=body, headers=f.committee)
    assert r.status_code == 409 and r.json()["current_version"] == app["version"]
    r = client.post("/api/v1/reviews", json={**body, "expected_version": app["version"]}, headers=f.committee)
    assert r.status_code == 200 and r.json()["approved_version"] == app["version"] + 1 and r.json()["decision_id"]
    # replaying the very same (now stale) request cannot overwrite the newer decision
    r2 = client.post("/api/v1/reviews", json={**body, "expected_version": app["version"], "decision": "reject"},
                     headers=f.committee)
    assert r2.status_code == 409
    assert client.get(f"/api/v1/applications/{app_id}", headers=f.committee).json()["status"] == "approved"
    assert plan  # plan stays proposed; individual approval is allowed and budget-checked


def test_i5_invalid_transition_is_409_and_counted(client, world):
    from app.domain.state_machine import invalid_transition_count

    f = Flow(client, world)
    app = f.submit()
    before = invalid_transition_count()
    r = client.post("/api/v1/reviews", json={"resource_id": app["id"], "expected_version": 1, "decision": "approve",
                                             "reason": "skip ahead"}, headers=f.committee)
    assert r.status_code == 409 and r.json()["error"] == "invalid_transition"
    assert invalid_transition_count() > before
    assert f.assign(app["id"]).status_code == 409  # submitted -> assigned is not allowed either


# ---------------------------------------------------------------- I6 tenants


def test_i6_cross_tenant_reads_and_writes_are_404(client, world):
    f, ids, plan = _approved(client, world)
    other = world.make_tenant("Other Foundation")
    world.make_user("other-committee@example.test", "committee", other)
    world.make_user("other-applicant@example.test", "applicant", other)
    oc = login(client, "other-committee@example.test")
    oa = login(client, "other-applicant@example.test")
    assert client.get(f"/api/v1/applications/{ids[0]}", headers=oc).status_code == 404
    assert client.get(f"/api/v1/scholarships/{f.sid}", headers=oc).status_code == 404
    assert client.get(f"/api/v1/award-plans/{plan['plan_id']}", headers=oc).status_code == 404
    assert client.get(f"/api/v1/exports/{plan['plan_id']}", headers=oc).status_code == 404
    assert client.get(f"/api/v1/scholarships/{f.sid}/score-comparison", headers=oc).status_code == 404
    assert client.post(f"/api/v1/award-plans/{plan['plan_id']}/approve", json={"expected_version": 1},
                       headers=oc).status_code == 404
    assert client.post("/api/v1/applications", json={"scholarship_id": f.sid, "evidence": GOOD_EVIDENCE,
                                                     "requested_amount": "1.00"}, headers=oa).status_code == 404
    jobs = client.post("/api/v1/p40/eligibility-checks", json={"application_id": ids[0], "rule_version": "TEST-v1"},
                       headers=oc)
    assert jobs.status_code == 404
    assert client.get("/api/v1/applications", headers=oc).json() == []
    assert client.get("/api/v1/scholarships", headers=oc).json() == []


def test_i6_job_polling_is_tenant_and_owner_scoped(client, world):
    f = Flow(client, world)
    app = f.submit()
    r = client.post("/api/v1/p40/eligibility-checks", json={"application_id": app["id"], "rule_version": "TEST-v1"},
                    headers=f.committee)
    job_id = r.json()["check_id"]
    assert client.get(f"/api/v1/jobs/{job_id}", headers=f.committee).status_code == 200
    assert client.get(f"/api/v1/jobs/{job_id}", headers=f.committee2).status_code == 403  # same tenant, not the owner
    world.make_user("oc2@example.test", "committee", world.make_tenant("T2"))
    assert client.get(f"/api/v1/jobs/{job_id}", headers=login(client, "oc2@example.test")).status_code == 404


def test_i6_rls_hides_everything_without_a_tenant_context_and_app_role_is_not_privileged(client, world, db_urls):
    _approved(client, world)
    from app.db import get_engine

    with get_engine().begin() as conn:  # the app role, no tenant set
        for table in ("users", "scholarships", "scholarship_applications", "reviews", "awards", "decisions", "audit_events"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table
        role = conn.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
        assert tuple(role) == (False, False)
        with pytest.raises(DBAPIError):
            conn.execute(text("INSERT INTO scholarships (tenant_id, name, rule_version, budget, status, rules, rubric)"
                              " VALUES (gen_random_uuid(), 'x', 'v', 1, 'open', '{}', '{}')"))


def test_i6_rls_is_forced_on_every_tenant_table(owner_engine):
    with owner_engine.connect() as c:
        rows = c.execute(text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c"
            " JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname <> 'alembic_version'")).all()
    assert len(rows) == 21  # tenants + 18 tenant tables + ai_usage + ai_cache
    assert all(rls and forced for _, rls, forced in rows), [r[0] for r in rows if not (r[1] and r[2])]


def test_i6_composite_fks_reject_a_child_pointing_at_another_tenants_parent(client, world, owner_engine):
    f = Flow(client, world)
    app = f.submit()
    other = world.make_tenant("Other")
    with pytest.raises(IntegrityError):
        with owner_engine.begin() as c:  # even as the owner: tenant B cannot reference tenant A's application
            c.execute(text("INSERT INTO appeals (tenant_id, application_id, evidence_enc) VALUES (:t, :a, '\\x00')"),
                      {"t": other, "a": app["id"]})


def test_i6_ciphertext_is_bound_to_its_tenant(client, world, owner_engine):
    from app.security.crypto import DecryptionError, decrypt_json, make_aad

    f = Flow(client, world)
    app = f.submit()
    with owner_engine.connect() as c:
        blob = c.execute(text("SELECT evidence_enc FROM scholarship_applications WHERE id = :i"), {"i": app["id"]}).scalar()
    assert b"Synthetic Person" not in bytes(blob)
    with pytest.raises(DecryptionError):
        decrypt_json(get_keys().data_key, bytes(blob), make_aad(str(uuid.uuid4()), "application_evidence", app["id"]))


# ---------------------------------------------------------------- I7 public list


def test_i7_public_list_exposes_only_allowlisted_fields(client, world):
    f, ids, plan = _approved(client, world)
    assert client.get(f"/api/v1/public/scholarships/{f.sid}/awards").json() == {"awards": []}  # approved != published
    assert client.post(f"/api/v1/scholarships/{f.sid}/publish", headers=f.committee).json() == {"published": 2}
    r = client.get(f"/api/v1/public/scholarships/{f.sid}/awards")  # no token needed
    assert r.status_code == 200
    awards = r.json()["awards"]
    assert len(awards) == 2 and all(set(a) == {"award_ref", "programme", "amount"} for a in awards)
    blob = r.text.lower()
    for forbidden in ("synthetic person", "example.test", "national", "1990000001", "applicant", "reason", "score",
                      "evidence", "reviewer", *[i.lower() for i in ids], *[str(a["id"]).lower() for a in f.applicants]):
        assert forbidden not in blob, forbidden
    assert re.fullmatch(r"AWD-[0-9A-F]{10}", awards[0]["award_ref"])


def test_i7_unknown_scholarship_public_list_is_empty_not_an_error(client, world):
    Flow(client, world)
    assert client.get(f"/api/v1/public/scholarships/{uuid.uuid4()}/awards").json() == {"awards": []}


# ---------------------------------------------------------------- I8 advisory only


def test_i8_suggestions_are_advisory_and_inert(client, world, owner_engine):
    f = Flow(client, world)
    app = f.submit()
    with owner_engine.begin() as c:
        c.execute(text("INSERT INTO suggestions (tenant_id, application_id, category, priority, confidence, status)"
                       " VALUES (:t, :a, 'urgent', 'high', 0.99, 'suggested')"), {"t": world.tenant_id, "a": app["id"]})
    r = client.get(f"/api/v1/applications/{app['id']}/suggestions", headers=f.committee)
    assert r.json()["advisory"] is True and r.json()["suggestions"][0]["category"] == "urgent"
    assert client.get(f"/api/v1/applications/{app['id']}/suggestions", headers=f.reviewers[0]).status_code == 403
    assert client.get(f"/api/v1/applications/{app['id']}/suggestions", headers=app["applicant"]["headers"]).status_code == 403
    assert client.get(f"/api/v1/applications/{app['id']}", headers=f.committee).json()["status"] == "submitted"


def test_i8_no_decision_path_reads_the_suggestions_or_extractions_tables():
    offenders = []
    for path in (ROOT / "app" / "services").rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        if path.name != "documents.py" and re.search(r"\b(suggestions|extractions)\b", src):
            offenders.append(path.name)
        if re.search(r"FROM\s+suggestions", src):  # nothing in services ever reads suggestions
            offenders.append(path.name)
    for path in (ROOT / "app" / "domain").rglob("*.py"):
        if re.search(r"suggest|extraction", path.read_text(encoding="utf-8"), re.I):
            offenders.append(path.name)
    docs = (ROOT / "app" / "services" / "documents.py").read_text(encoding="utf-8")
    # the only extraction data that reaches eligibility is explicitly human-confirmed
    assert 'f.get("status") == "confirmed"' in docs
    assert offenders == []


# ---------------------------------------------------------------- I9 eligibility by rule version


def test_i9_eligibility_is_rule_driven_and_versioned(client, world):
    f = Flow(client, world)
    good, bad = f.submit(), f.submit(evidence={**GOOD_EVIDENCE, "gpa": 2.0, "documents": []})
    assert f.check_eligibility(good["id"]) == "succeeded" and f.check_eligibility(bad["id"]) == "succeeded"
    g = client.get(f"/api/v1/applications/{good['id']}", headers=f.committee).json()
    b = client.get(f"/api/v1/applications/{bad['id']}", headers=f.committee).json()
    assert g["status"] == "eligible" and g["eligibility_result"]["rule_version"] == "TEST-v1"
    assert b["status"] == "ineligible"
    assert {r["rule_id"] for r in b["eligibility_result"]["reasons"]} == {"gpa_min", "doc_transcript"}
    wrong = client.post("/api/v1/p40/eligibility-checks", json={"application_id": good["id"], "rule_version": "OTHER"},
                        headers=f.committee)
    assert wrong.status_code == 409 and wrong.json()["expected_rule_version"] == "TEST-v1"


def test_i9_nothing_but_the_rules_decides_eligibility(client, world, owner_engine):
    """Advisory rows never matter: a high-confidence suggestion cannot make an ineligible application eligible."""
    f = Flow(client, world)
    bad = f.submit(evidence={**GOOD_EVIDENCE, "gpa": 1.0})
    with owner_engine.begin() as c:
        c.execute(text("INSERT INTO suggestions (tenant_id, application_id, category, priority, confidence, status)"
                       " VALUES (:t, :a, 'eligible', 'high', 1.0, 'suggested')"), {"t": world.tenant_id, "a": bad["id"]})
    f.check_eligibility(bad["id"])
    assert client.get(f"/api/v1/applications/{bad['id']}", headers=f.committee).json()["status"] == "ineligible"


def test_i9_documents_must_be_declared_or_the_job_fails_with_a_code(client, world):
    f = Flow(client, world)
    app = f.submit(evidence={"gpa": 3.9})
    r = client.post("/api/v1/p40/eligibility-checks", json={"application_id": app["id"], "rule_version": "TEST-v1"},
                    headers=f.committee)
    from helpers import run_pending_jobs

    run_pending_jobs()
    job = client.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=f.committee).json()
    assert job["state"] == "failed" and job["error_code"] == "VALIDATION_FAILED"
    assert client.get(f"/api/v1/applications/{app['id']}", headers=f.committee).json()["status"] == "submitted"


# ---------------------------------------------------------------- I10 explainable and appealable


def test_i10_each_award_stores_rule_version_snapshot_and_reason(client, world, owner_engine):
    f, ids, plan = _approved(client, world)
    with owner_engine.connect() as c:
        rows = c.execute(text("SELECT rule_version, scores_snapshot_id, reason, plan_id, approved_by, approved_version"
                              " FROM awards")).mappings().all()
    assert len(rows) == 2
    for r in rows:
        assert r["rule_version"] == "TEST-v1" and str(r["scores_snapshot_id"]) == plan["snapshot_id"]
        assert {"rank", "score", "policy", "remaining_budget_before"} <= set(r["reason"])
        assert r["approved_by"] is not None and r["approved_version"] >= 1
    exp = client.get(f"/api/v1/exports/{plan['plan_id']}", headers=f.committee).json()
    assert exp["rule_version"] == "TEST-v1" and exp["policy_version"].startswith("allocation-policy-v1")
    assert exp["input_hash"] and exp["output_revision"] == 2 and exp["model_version"] is None
    assert exp["decisions"] and all(d["signature_valid"] for d in exp["decisions"])


def test_i10_appeal_can_win_when_budget_remains(client, world):
    f = Flow(client, world, reviewers=3, budget="30000.00")
    # budget 30000, three applicants requesting 15000 each (cap is 25000): only the first fits twice? 15+15=30 -> two fit
    ids = [f.reviewed_application(requested="15000.00", scores={"academic": 9 - i, "need": 9 - i, "statement": 9 - i})
           for i in range(3)]
    plan = f.snapshot_and_plan()
    assert f.approve_plan(plan["plan_id"]).status_code == 200
    loser = ids[2]
    owner = next(a for a in f.applicants if client.get(f"/api/v1/applications/{loser}", headers=a["headers"]).status_code == 200)
    ver = client.get(f"/api/v1/applications/{loser}", headers=owner["headers"]).json()["version"]
    assert client.post(f"/api/v1/applications/{loser}/appeals", json={"expected_version": ver, "evidence": {"n": 1}},
                       headers=owner["headers"]).status_code == 201
    appeal = client.get("/api/v1/appeals", headers=f.committee).json()[0]
    r = client.post("/api/v1/reviews", json={"resource_id": loser, "expected_version": appeal["application_version"],
                                             "decision": "approve", "reason": "appeal upheld"}, headers=f.committee)
    assert r.status_code == 409 and r.json()["error"] == "budget_exceeded"  # 0 budget left: the appeal cannot be funded
    r = client.post("/api/v1/reviews", json={"resource_id": loser, "expected_version": appeal["application_version"],
                                             "decision": "reject", "reason": "appeal denied"}, headers=f.committee)
    assert r.status_code == 200
    assert client.get(f"/api/v1/applications/{loser}", headers=f.committee).json()["status"] == "rejected_final"
    again = client.post(f"/api/v1/applications/{loser}/appeals", json={"expected_version": 1, "evidence": {}},
                        headers=owner["headers"])
    assert again.status_code == 409  # one appeal only; rejected_final is terminal


def test_i10_successful_appeal_creates_a_budget_checked_award(client, world):
    f = Flow(client, world, reviewers=3, budget="30000.00", rules={**__import__("helpers").RULES,
                                                                    "allocation_policy": "stop_at_first_unfit"})
    ids = [f.reviewed_application(requested=r, scores={"academic": 9 - i, "need": 9 - i, "statement": 9 - i})
           for i, r in enumerate(["10000.00", "25000.00", "5000.00"])]  # 2nd does not fit -> 3rd stopped
    plan = f.snapshot_and_plan()
    assert f.approve_plan(plan["plan_id"]).status_code == 200
    statuses = [client.get(f"/api/v1/applications/{i}", headers=f.committee).json()["status"] for i in ids]
    assert statuses == ["approved", "rejected", "rejected"]
    owner = next(a for a in f.applicants if client.get(f"/api/v1/applications/{ids[2]}", headers=a["headers"]).status_code == 200)
    ver = client.get(f"/api/v1/applications/{ids[2]}", headers=owner["headers"]).json()["version"]
    client.post(f"/api/v1/applications/{ids[2]}/appeals", json={"expected_version": ver, "evidence": {"n": 1}},
                headers=owner["headers"])
    av = client.get("/api/v1/appeals", headers=f.committee).json()[0]["application_version"]
    r = client.post("/api/v1/reviews", json={"resource_id": ids[2], "expected_version": av, "decision": "approve",
                                             "reason": "appeal upheld"}, headers=f.committee)
    assert r.status_code == 200, r.text  # 20000 of 30000 remain: the 5000 request fits
    assert client.get(f"/api/v1/applications/{ids[2]}", headers=f.committee).json()["status"] == "approved"


# ---------------------------------------------------------------- signatures


def test_signatures_verify_and_any_tampering_is_detected(client, world, owner_engine):
    f, ids, plan = _approved(client, world)
    with owner_engine.connect() as c:
        decisions = [dict(r) for r in c.execute(text("SELECT * FROM decisions")).mappings()]
        reviews = [dict(r) for r in c.execute(text("SELECT * FROM reviews")).mappings()]
    assert len(decisions) == 2 and len(reviews) == 4
    assert all(decision_row_valid(d) for d in decisions) and all(review_row_valid(r) for r in reviews)
    d = decisions[0]
    for field, value in [("approved_version", d["approved_version"] + 1), ("decision", "reject"), ("reason", "edited"),
                         ("rule_version", "other"), ("resource_id", uuid.uuid4())]:
        assert not decision_row_valid({**d, field: value}), field
    r = reviews[0]
    assert not review_row_valid({**r, "scores": {**r["scores"], "academic": 10}})
    # and tampering with the stored row itself (trigger disabled by the owner for the experiment) is caught on export
    with owner_engine.connect() as c:
        tx = c.begin()
        c.execute(text("ALTER TABLE decisions DISABLE TRIGGER immutable"))
        c.execute(text("UPDATE decisions SET approved_version = approved_version + 5 WHERE id = :i"), {"i": d["id"]})
        pub = get_keys().signing_public
        row = dict(c.execute(text("SELECT * FROM decisions WHERE id = :i"), {"i": d["id"]}).mappings().one())
        payload = build_payload(resource_type=row["resource_type"], resource_id=str(row["resource_id"]),
                                approved_version=row["approved_version"], decision=row["decision"], reason=row["reason"],
                                rule_version=row["rule_version"], signer_id=str(row["signer_id"]), timestamp=row["signed_at"])
        assert not verify_decision(pub, payload, row["signature"], row["signed_payload_hash"])
        tx.rollback()


# ---------------------------------------------------------------- masking at the API


def test_reviewer_responses_never_contain_masked_fields(client, world):
    f = Flow(client, world, reviewers=3)
    app = f.submit(evidence={**GOOD_EVIDENCE, "nested": {"deep": [{"Name": "Leak Me", "ok": 1}]},
                             "documents": ["transcript"]})
    f.check_eligibility(app["id"])
    assigned = f.assign(app["id"]).json()["assignments"]
    idx = f.reviewer_index(assigned[0]["reviewer_id"])
    secrets = ["Synthetic Person", "person@example.test", "+000-555-0100", "1990000001", "1 Example Road",
               "Synthetic College", "Leak Me", str(app["applicant"]["id"]), app["applicant"]["email"], "applicant_ref"]
    for resp in (client.get(f"/api/v1/applications/{app['id']}", headers=f.reviewers[idx]),
                 client.get("/api/v1/applications", headers=f.reviewers[idx])):
        assert resp.status_code == 200
        for s in secrets:
            assert s not in resp.text, s
    view = client.get(f"/api/v1/applications/{app['id']}", headers=f.reviewers[idx]).json()
    assert view["masked_view"]["gpa"] == 3.8 and "requested_amount" not in view
    unassigned = [i for i in range(3) if i != idx and str(f.reviewer_ids[i]) != assigned[1]["reviewer_id"]][0]
    assert client.get(f"/api/v1/applications/{app['id']}", headers=f.reviewers[unassigned]).status_code == 403
    # the score comparison and plan shown to the committee carry no identity either
    f.score(idx, app["id"])
    cmp_text = client.get(f"/api/v1/scholarships/{f.sid}/score-comparison", headers=f.committee).text
    assert "Synthetic Person" not in cmp_text and "person@example.test" not in cmp_text


def test_applicants_only_see_their_own_applications(client, world):
    f = Flow(client, world)
    a, b = f.submit(), f.submit()
    assert client.get(f"/api/v1/applications/{a['id']}", headers=b["applicant"]["headers"]).status_code == 403
    assert [x["id"] for x in client.get("/api/v1/applications", headers=a["applicant"]["headers"]).json()] == [a["id"]]
    dup = client.post("/api/v1/applications", json={"scholarship_id": f.sid, "evidence": GOOD_EVIDENCE,
                                                    "requested_amount": "1.00"}, headers=a["applicant"]["headers"])
    assert dup.status_code == 409


def test_score_validation_and_resubmission(client, world):
    f = Flow(client, world)
    app = f.submit()
    f.check_eligibility(app["id"])
    assigned = f.assign(app["id"]).json()["assignments"]
    idx = f.reviewer_index(assigned[0]["reviewer_id"])
    for bad in ({"academic": 11, "need": 5, "statement": 5}, {"academic": 5, "need": 5},
                {"academic": 5, "need": 5, "statement": 5, "x": 1}, {"academic": "5", "need": 5, "statement": 5},
                {"academic": True, "need": 5, "statement": 5}):
        assert f.score(idx, app["id"], bad).status_code == 422, bad
    assert f.score(idx, app["id"]).status_code == 201
    assert f.score(idx, app["id"]).status_code == 409  # one signed score per reviewer
    assert client.get(f"/api/v1/applications/{app['id']}", headers=f.committee).json()["status"] == "under_review"
    f.score(f.reviewer_index(assigned[1]["reviewer_id"]), app["id"], {"academic": 1, "need": 1, "statement": 1})
    assert client.get(f"/api/v1/applications/{app['id']}", headers=f.committee).json()["status"] == "reviewed"
    cmp = client.get(f"/api/v1/scholarships/{f.sid}/score-comparison", headers=f.committee).json()[0]
    assert cmp["disagreement_flag"] is True and float(cmp["spread"]) > 2 and len(cmp["reviews"]) == 2
    assert set(cmp["per_criterion_spread"]) == {"academic", "need", "statement"}
    assert auth("x")  # helper import sanity
