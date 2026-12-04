"""Auth, RBAC, CORS, input handling, idempotency, jobs reliability (CLAUDE.md section 15.2)."""

from __future__ import annotations

import uuid

import pytest
from helpers import GOOD_EVIDENCE, PASSWORD, RUBRIC, RULES, Flow, auth, login, run_pending_jobs
from sqlalchemy import text

from app.db import tenant_ctx

# ---------------------------------------------------------------- auth & tokens


def test_login_me_logout_and_reuse_after_logout(client, world):
    world.make_user("u@example.test", "committee")
    r = client.post("/api/v1/auth/login", json={"email": "u@example.test", "password": PASSWORD})
    body = r.json()
    assert r.status_code == 200 and body["role"] == "committee" and len(body["token"]) >= 40 and body["expires_at"]
    h = auth(body["token"])
    assert client.get("/api/v1/auth/me", headers=h).json()["role"] == "committee"
    assert client.post("/api/v1/auth/logout", headers=h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401  # revoked token cannot be reused


def test_expired_token_is_rejected_and_only_a_hash_is_stored(client, world, owner_engine):
    world.make_user("u@example.test", "committee")
    token = client.post("/api/v1/auth/login", json={"email": "u@example.test", "password": PASSWORD}).json()["token"]
    with owner_engine.begin() as c:
        stored = c.execute(text("SELECT token_hash FROM auth_tokens")).scalar()
        assert token not in stored and len(stored) == 64
        c.execute(text("UPDATE auth_tokens SET expires_at = now() - interval '1 second'"))
    assert client.get("/api/v1/auth/me", headers=auth(token)).status_code == 401


def test_deactivated_user_loses_access(client, world, owner_engine):
    world.make_user("u@example.test", "committee")
    h = login(client, "u@example.test")
    with owner_engine.begin() as c:
        c.execute(text("UPDATE users SET active = false"))
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401
    assert client.post("/api/v1/auth/login", json={"email": "u@example.test", "password": PASSWORD}).status_code == 401


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer "}])
def test_missing_or_bad_tokens_are_401(client, world, headers):
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_login_is_generic_and_locks_out_after_repeated_failures(client, world):
    world.make_user("u@example.test", "committee")
    a = client.post("/api/v1/auth/login", json={"email": "u@example.test", "password": "wrong-password-1"})
    b = client.post("/api/v1/auth/login", json={"email": "nobody@example.test", "password": "wrong-password-1"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()  # no user enumeration
    for _ in range(5):
        client.post("/api/v1/auth/login", json={"email": "u@example.test", "password": "wrong-password-1"})
    locked = client.post("/api/v1/auth/login", json={"email": "u@example.test", "password": PASSWORD})
    assert locked.status_code == 401 and "Too many" in locked.json()["message"]  # even the right password is refused


def test_register_creates_applicants_only(client, world):
    world.make_tenant("T")
    r = client.post("/api/v1/auth/register", json={"email": "new@example.test", "password": "a-long-password-1"})
    assert r.status_code == 201 and r.json()["role"] == "applicant"
    assert client.post("/api/v1/auth/login", json={"email": "new@example.test", "password": "a-long-password-1"}).json()["role"] == "applicant"
    assert client.post("/api/v1/auth/register", json={"email": "x@example.test", "password": "a-long-password-1",
                                                      "role": "admin"}).status_code == 422
    assert client.post("/api/v1/auth/register", json={"email": "new@example.test", "password": "a-long-password-1"}).status_code == 409
    assert client.post("/api/v1/auth/register", json={"email": "y@example.test", "password": "short"}).status_code == 422


# ---------------------------------------------------------------- RBAC on every endpoint

ROLES = ("admin", "committee", "reviewer", "applicant")
U = str(uuid.uuid4())
# (method, path, allowed roles, json body)
MATRIX = [
    ("POST", "/api/v1/users", {"admin"}, {"email": "q@example.test", "password": "a-long-password-1", "role": "reviewer"}),
    ("GET", "/api/v1/users", {"admin"}, None),
    # reviewers may declare only their own conflicts (object-level 403 for any other reviewer_id); see next test
    ("POST", "/api/v1/conflicts", {"admin", "committee"}, {"reviewer_id": U, "applicant_ref": "x", "reason": "r"}),
    ("GET", "/api/v1/conflicts", {"admin", "committee"}, None),
    ("POST", "/api/v1/scholarships", {"admin", "committee"}, {}),
    ("GET", "/api/v1/scholarships", {"admin", "committee", "applicant"}, None),
    ("GET", f"/api/v1/scholarships/{U}", {"admin", "committee"}, None),
    ("GET", f"/api/v1/scholarships/{U}/score-comparison", {"committee"}, None),
    ("POST", f"/api/v1/scholarships/{U}/scores-snapshots", {"committee"}, None),
    ("GET", f"/api/v1/scholarships/{U}/award-plans", {"committee"}, None),
    ("POST", f"/api/v1/scholarships/{U}/publish", {"committee"}, None),
    ("POST", "/api/v1/applications", {"applicant"}, {}),
    ("GET", "/api/v1/applications", {"applicant", "reviewer", "committee"}, None),
    ("GET", f"/api/v1/applications/{U}", {"applicant", "reviewer", "committee"}, None),
    ("POST", f"/api/v1/applications/{U}/assign-reviewers", {"committee"}, None),
    ("POST", f"/api/v1/applications/{U}/scores", {"reviewer"}, {"scores": {}}),
    ("POST", f"/api/v1/applications/{U}/appeals", {"applicant"}, {"expected_version": 1, "evidence": {}}),
    ("GET", "/api/v1/appeals", {"committee"}, None),
    ("GET", f"/api/v1/applications/{U}/suggestions", {"admin", "committee"}, None),
    ("POST", f"/api/v1/applications/{U}/documents", {"applicant"}, None),
    ("GET", f"/api/v1/applications/{U}/documents", {"applicant", "committee"}, None),
    ("GET", f"/api/v1/documents/{U}/extraction", {"applicant", "committee"}, None),
    ("POST", f"/api/v1/documents/{U}/extraction/confirm", {"applicant", "committee"},
     {"expected_version": 1, "values": {"cgpa": 3.5}}),
    ("GET", f"/api/v1/documents/{U}/download", {"applicant", "committee"}, None),
    ("POST", "/api/v1/p40/eligibility-checks", {"committee"}, {"application_id": U, "rule_version": "v"}),
    ("POST", "/api/v1/p40/award-plans", {"committee"}, {"scholarship_id": U, "reviewed_scores_snapshot": U}),
    ("POST", "/api/v1/reviews", {"committee"}, {"resource_id": U, "expected_version": 1, "decision": "approve", "reason": "r"}),
    ("GET", f"/api/v1/award-plans/{U}", {"committee"}, None),
    ("POST", f"/api/v1/award-plans/{U}/approve", {"committee"}, {"expected_version": 1}),
    ("GET", f"/api/v1/exports/{U}", {"committee", "admin"}, None),
]


@pytest.mark.parametrize("method,path,allowed,body", MATRIX, ids=[f"{m} {p[:40]}" for m, p, _, _ in MATRIX])
def test_every_endpoint_enforces_roles(client, world, method, path, allowed, body):
    for role in ROLES:
        world.make_user(f"{role}@example.test", role)
    assert client.request(method, path, json=body).status_code == 401, "unauthenticated"
    for role in ROLES:
        h = login(client, f"{role}@example.test")
        status = client.request(method, path, json=body, headers=h).status_code
        if role in allowed:
            assert status != 403 and status != 401, (role, status)
        else:
            assert status == 403, (role, status)


def test_reviewers_can_declare_only_their_own_conflicts(client, world):
    f = Flow(client, world)
    mine, theirs = f.reviewer_ids[0], f.reviewer_ids[1]
    body = {"applicant_ref": "someone", "reason": "relative"}
    assert client.post("/api/v1/conflicts", json={**body, "reviewer_id": str(mine)}, headers=f.reviewers[0]).status_code == 201
    assert client.post("/api/v1/conflicts", json={**body, "reviewer_id": str(theirs)}, headers=f.reviewers[0]).status_code == 403
    assert client.post("/api/v1/conflicts", json={**body, "reviewer_id": str(uuid.uuid4())}, headers=f.admin).status_code == 404


def test_matrix_covers_every_authenticated_route(client):
    from app.main import create_app

    open_paths = {"/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/public/scholarships/{scholarship_id}/awards",
                  "/api/v1/auth/logout", "/api/v1/auth/me", "/api/v1/jobs/{job_id}"}
    declared = {(m, p) for m, p, _, _ in MATRIX}
    actual = set()
    for r in create_app().routes:
        path = getattr(r, "path", "")
        if path.startswith("/api/v1") and path not in open_paths:
            for m in r.methods - {"HEAD", "OPTIONS"}:
                actual.add((m, path))
    normalised = {(m, __import__("re").sub(r"/[0-9a-f-]{36}", "/{x}", p)) for m, p in declared}
    uncovered = {(m, p) for m, p in actual if (m, __import__("re").sub(r"\{[^}]+\}", "{x}", p)) not in normalised}
    assert uncovered == set()


# ---------------------------------------------------------------- CORS and headers


def test_cors_allows_only_the_configured_origin_and_never_a_wildcard(client):
    ok = client.options("/api/v1/auth/login", headers={"Origin": "http://localhost:8080",
                                                       "Access-Control-Request-Method": "POST",
                                                       "Access-Control-Request-Headers": "authorization,content-type"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:8080"
    assert "access-control-allow-credentials" not in ok.headers
    bad = client.options("/api/v1/auth/login", headers={"Origin": "https://evil.example",
                                                        "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
    simple = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in simple.headers
    assert client.get("/healthz", headers={"Origin": "http://localhost:8080"}).headers["access-control-allow-origin"] == "http://localhost:8080"


def test_wildcard_origin_config_refuses_to_start(monkeypatch):
    from app.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("FRONTEND_ORIGINS", "*")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError):
            create_app()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_security_headers_present(client):
    h = client.get("/healthz").headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer" and "max-age" in h["strict-transport-security"]
    assert "default-src 'none'" in h["content-security-policy"] and h["cache-control"] == "no-store"


# ---------------------------------------------------------------- input validation


def test_malformed_and_oversized_inputs_are_422(client, world):
    f = Flow(client, world)
    a = f.applicant()
    base = {"scholarship_id": f.sid, "evidence": GOOD_EVIDENCE, "requested_amount": "10.00"}
    post = lambda body: client.post("/api/v1/applications", json=body, headers=a["headers"]).status_code  # noqa: E731
    assert post({**base, "requested_amount": "-5"}) == 422
    assert post({**base, "requested_amount": "abc"}) == 422
    assert post({**base, "requested_amount": "1.234"}) == 422
    assert post({**base, "scholarship_id": "not-a-uuid"}) == 422
    assert post({**base, "status": "approved"}) == 422  # no client-supplied status fields
    assert post({**base, "evidence": "text"}) == 422
    assert post({**base, "evidence": {"statement": "x" * 70_000}}) == 422
    assert post({"scholarship_id": f.sid}) == 422
    assert client.post("/api/v1/applications", content=b"{not json", headers={**a["headers"], "Content-Type": "application/json"}).status_code == 422
    bad_rules = {"name": "S", "rule_version": "v", "budget": "10", "rubric": RUBRIC, "rules": {"rules": [{"id": "x", "type": "eval"}]}}
    assert client.post("/api/v1/scholarships", json=bad_rules, headers=f.committee).status_code == 422
    bad_rubric = {"name": "S", "rule_version": "v", "budget": "10", "rules": RULES, "rubric": {"criteria": []}}
    assert client.post("/api/v1/scholarships", json=bad_rubric, headers=f.committee).status_code == 422
    assert client.post("/api/v1/scholarships", json={"name": "S", "rule_version": "v", "budget": "-1", "rules": RULES,
                                                     "rubric": RUBRIC}, headers=f.committee).status_code == 422
    assert client.post("/api/v1/reviews", json={"resource_id": f.sid, "expected_version": 0, "decision": "maybe", "reason": ""},
                       headers=f.committee).status_code == 422


def test_sql_metacharacters_are_just_data(client, world):
    f = Flow(client, world)
    app = f.submit(evidence={**GOOD_EVIDENCE, "statement": "'; DROP TABLE users; --"})
    assert client.get(f"/api/v1/applications/{app['id']}", headers=f.committee).json()["evidence"]["statement"].startswith("'; DROP")
    assert client.get("/api/v1/applications", params={"status": "x' OR '1'='1"}, headers=f.committee).json() == []


# ---------------------------------------------------------------- idempotency and job reliability


def test_idempotency_key_reuses_the_job_and_rejects_a_different_request(client, world):
    f = Flow(client, world)
    a, b = f.submit(), f.submit()
    body = {"application_id": a["id"], "rule_version": "TEST-v1"}
    h = {**f.committee, "Idempotency-Key": "key-1"}
    r1 = client.post("/api/v1/p40/eligibility-checks", json=body, headers=h)
    r2 = client.post("/api/v1/p40/eligibility-checks", json=body, headers=h)
    assert r1.status_code == r2.status_code == 202 and r1.json() == r2.json()
    other = client.post("/api/v1/p40/eligibility-checks", json={**body, "application_id": b["id"]}, headers=h)
    assert other.status_code == 409
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        assert ctx.conn.execute(text("SELECT count(*) FROM jobs WHERE kind = 'eligibility_check'")).scalar() == 1
        assert ctx.conn.execute(text(
            "SELECT count(*) FROM outbox o JOIN jobs j ON j.id = o.job_id WHERE j.kind = 'eligibility_check'")).scalar() == 1
    # without a key, the same request still maps to the same job
    r3 = client.post("/api/v1/p40/eligibility-checks", json={**body, "application_id": b["id"]}, headers=f.committee)
    r4 = client.post("/api/v1/p40/eligibility-checks", json={**body, "application_id": b["id"]}, headers=f.committee)
    assert r3.json() == r4.json() and r3.json() != r1.json()


def test_award_plan_idempotency_returns_the_same_plan_id(client, world):
    f = Flow(client, world, reviewers=3)
    f.reviewed_application()
    snap = client.post(f"/api/v1/scholarships/{f.sid}/scores-snapshots", headers=f.committee).json()["snapshot_id"]
    body = {"scholarship_id": f.sid, "reviewed_scores_snapshot": snap}
    h = {**f.committee, "Idempotency-Key": "plan-1"}
    r1, r2 = (client.post("/api/v1/p40/award-plans", json=body, headers=h).json() for _ in range(2))
    assert r1 == r2
    run_pending_jobs()
    run_pending_jobs()
    plans = client.get(f"/api/v1/scholarships/{f.sid}/award-plans", headers=f.committee).json()
    assert [p["id"] for p in plans] == [r1["plan_id"]]


def test_replayed_job_does_not_duplicate_output(client, world):
    from app.services.jobs import run_job

    f = Flow(client, world, reviewers=3)
    for i in range(2):
        f.reviewed_application(scores={"academic": 9 - i, "need": 9 - i, "statement": 9 - i})
    plan = f.snapshot_and_plan()
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        job_id = ctx.conn.execute(text("SELECT id FROM jobs WHERE kind = 'award_plan'")).scalar()
    for _ in range(3):  # at-least-once delivery: the same message arrives again and again
        assert run_job(world.tenant_id, job_id) == "succeeded"
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        assert ctx.conn.execute(text("SELECT count(*) FROM award_plans")).scalar() == 1
        assert ctx.conn.execute(text("SELECT count(*) FROM awards")).scalar() == 2
        assert ctx.conn.execute(text("SELECT attempts FROM jobs WHERE id = :i"), {"i": job_id}).scalar() == 1
    assert plan["job"]["state"] == "succeeded"


def test_worker_crash_midway_leaves_no_partial_plan_and_retry_applies_once(client, world, monkeypatch):
    from app.services import jobs, plans

    f = Flow(client, world, reviewers=3)
    for i in range(2):
        f.reviewed_application(scores={"academic": 9 - i, "need": 9 - i, "statement": 9 - i})
    snap = client.post(f"/api/v1/scholarships/{f.sid}/scores-snapshots", headers=f.committee).json()["snapshot_id"]
    r = client.post("/api/v1/p40/award-plans", json={"scholarship_id": f.sid, "reviewed_scores_snapshot": snap}, headers=f.committee)
    sent: list[dict] = []
    jobs.dispatch_outbox(sent.append)
    tenant, job_id = uuid.UUID(sent[0]["tenant_id"]), uuid.UUID(sent[0]["job_id"])

    original = plans.transition_application
    calls = {"n": 0}

    def crash_on_second_application(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("worker died")  # after the plan row, awards and one transition were written
        return original(*a, **kw)

    monkeypatch.setattr(plans, "transition_application", crash_on_second_application)
    with pytest.raises(RuntimeError):
        jobs.run_job(tenant, job_id)
    with tenant_ctx(world.tenant_id, None, "system") as ctx:  # everything rolled back together
        assert ctx.conn.execute(text("SELECT count(*) FROM award_plans")).scalar() == 0
        assert ctx.conn.execute(text("SELECT count(*) FROM awards")).scalar() == 0
        assert ctx.conn.execute(text("SELECT count(*) FROM scholarship_applications WHERE status = 'proposed'")).scalar() == 0
        assert ctx.conn.execute(text("SELECT state, attempts FROM jobs WHERE id = :i"), {"i": job_id}).one() == ("running", 1)
    monkeypatch.setattr(plans, "transition_application", original)
    assert jobs.run_job(tenant, job_id) == "succeeded"  # Celery's retry
    assert jobs.run_job(tenant, job_id) == "succeeded"  # and a stray duplicate delivery
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        assert ctx.conn.execute(text("SELECT count(*) FROM award_plans")).scalar() == 1
        assert ctx.conn.execute(text("SELECT count(*) FROM awards")).scalar() == 2
        assert ctx.conn.execute(text("SELECT attempts FROM jobs WHERE id = :i"), {"i": job_id}).scalar() == 2
    assert client.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=f.committee).json()["output_refs"] == {"plan_id": r.json()["plan_id"]}


def test_attempts_are_bounded_and_a_failed_job_carries_an_error_code(client, world, monkeypatch):
    from app.services import jobs, plans

    f = Flow(client, world, reviewers=3)
    f.reviewed_application()
    snap = client.post(f"/api/v1/scholarships/{f.sid}/scores-snapshots", headers=f.committee).json()["snapshot_id"]
    r = client.post("/api/v1/p40/award-plans", json={"scholarship_id": f.sid, "reviewed_scores_snapshot": snap}, headers=f.committee)
    sent: list[dict] = []
    jobs.dispatch_outbox(sent.append)
    tenant, job_id = uuid.UUID(sent[0]["tenant_id"]), uuid.UUID(sent[0]["job_id"])
    monkeypatch.setattr(plans, "run_plan_job", lambda ctx, job: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(jobs, "_handlers", lambda: {"award_plan": plans.run_plan_job})
    for _ in range(jobs.MAX_ATTEMPTS):
        with pytest.raises(RuntimeError):
            jobs.run_job(tenant, job_id)
    assert jobs.run_job(tenant, job_id) == "failed"  # attempt budget exhausted: no further execution
    job = client.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=f.committee).json()
    assert job["state"] == "failed" and job["error_code"] == "MAX_ATTEMPTS"


def test_celery_gives_up_with_internal_error_code(client, world):
    from app.services.jobs import mark_failed

    f = Flow(client, world)
    app = f.submit()
    r = client.post("/api/v1/p40/eligibility-checks", json={"application_id": app["id"], "rule_version": "TEST-v1"}, headers=f.committee)
    mark_failed(world.tenant_id, uuid.UUID(r.json()["job_id"]), "INTERNAL_ERROR")
    assert client.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=f.committee).json()["error_code"] == "INTERNAL_ERROR"


def test_outbox_is_at_least_once(client, world):
    from app.services.jobs import dispatch_outbox

    f = Flow(client, world)
    app = f.submit()
    client.post("/api/v1/p40/eligibility-checks", json={"application_id": app["id"], "rule_version": "TEST-v1"}, headers=f.committee)

    def broker_down(_):
        raise ConnectionError("redis unavailable")

    with pytest.raises(ConnectionError):
        dispatch_outbox(broker_down)
    sent: list[dict] = []
    assert dispatch_outbox(sent.append) == 2  # nothing lost: suggest job (from submit) + eligibility job
    assert dispatch_outbox(sent.append) == 0  # and it is not sent again once marked
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        assert ctx.conn.execute(text("SELECT count(*) FROM outbox WHERE dispatched_at IS NULL")).scalar() == 0


def test_job_and_outbox_rows_are_created_atomically(client, world, monkeypatch):
    from app.services import jobs

    f = Flow(client, world)
    app = f.submit()
    monkeypatch.setattr(jobs.audit, "write", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("fail after inserts")))
    with pytest.raises(RuntimeError):
        client.post("/api/v1/p40/eligibility-checks", json={"application_id": app["id"], "rule_version": "TEST-v1"}, headers=f.committee)
    with tenant_ctx(world.tenant_id, None, "system") as ctx:
        assert ctx.conn.execute(text("SELECT count(*) FROM jobs WHERE kind = 'eligibility_check'")).scalar() == 0
        assert ctx.conn.execute(text(
            "SELECT count(*) FROM outbox o JOIN jobs j ON j.id = o.job_id WHERE j.kind = 'eligibility_check'")).scalar() == 0


def test_every_state_change_writes_an_audit_event_and_reads_of_evidence_are_audited(client, world, owner_engine):
    f, = (Flow(client, world),)
    app = f.submit()
    f.check_eligibility(app["id"])
    client.get(f"/api/v1/applications/{app['id']}", headers=f.committee)
    with owner_engine.connect() as c:
        actions = [r[0] for r in c.execute(text("SELECT action FROM audit_events ORDER BY at, id"))]
        hashes = c.execute(text("SELECT before_hash, after_hash FROM audit_events WHERE action = 'application.validated->eligible'")).one()
    for expected in ("application.submit", "application.submitted->validated", "application.validated->eligible",
                     "application.read_evidence", "login", "scholarship.create"):
        assert expected in actions, expected
    assert all(len(h) == 64 for h in hashes)  # hashes of state only, never evidence text
    with owner_engine.connect() as c:
        assert "Synthetic Person" not in str(c.execute(text("SELECT * FROM audit_events")).all())
