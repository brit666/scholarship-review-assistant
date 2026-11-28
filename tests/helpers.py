"""Workflow helpers shared by integration tests (drive the real API; run jobs through the real runner)."""

from __future__ import annotations

import uuid
from typing import Any

PASSWORD = "Test-Password-123"

RUBRIC = {
    "version": "rubric-test-1",
    "disagreement_threshold": 2.0,
    "criteria": [
        {"id": "academic", "min": 0, "max": 10, "weight": 0.4},
        {"id": "need", "min": 0, "max": 10, "weight": 0.4},
        {"id": "statement", "min": 0, "max": 10, "weight": 0.2},
    ],
}
RULES = {
    "allocation_policy": "stop_at_first_unfit",
    "cap_per_award": "25000.00",
    "rules": [
        {"id": "gpa_min", "type": "min", "field": "gpa", "value": 3.5, "message": "GPA must be at least 3.5"},
        {"id": "doc_transcript", "type": "required_document", "document": "transcript", "message": "Transcript required"},
    ],
}
GOOD_EVIDENCE = {
    "name": "Synthetic Person", "email": "person@example.test", "phone": "+000-555-0100", "national_id": "1990000001",
    "address": {"line1": "1 Example Road", "district": "Beta"}, "institution": "Synthetic College",
    "gpa": 3.8, "family_income": 100000, "documents": ["transcript"], "statement": "I need support.",
}


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def login(client, email: str, password: str = PASSWORD) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return auth(r.json()["token"])


def run_pending_jobs() -> int:
    """Dispatch the outbox and execute each job inline (what beat + a worker do in production)."""
    from app.services.jobs import dispatch_outbox, run_job

    sent: list[dict[str, str]] = []
    n = dispatch_outbox(sent.append)
    for p in sent:
        run_job(uuid.UUID(p["tenant_id"]), uuid.UUID(p["job_id"]))
    return n


class Flow:
    """A committee member, reviewers and a scholarship, with helpers to push applications through states."""

    def __init__(self, client, world, reviewers: int = 3, **sch_overrides: Any) -> None:
        self.client, self.world = client, world
        self.admin_id = world.make_user("admin@example.test", "admin")
        self.committee_id = world.make_user("committee@example.test", "committee")
        self.committee2_id = world.make_user("committee2@example.test", "committee")
        self.reviewer_ids = [world.make_user(f"reviewer{i}@example.test", "reviewer") for i in range(reviewers)]
        self.admin = login(client, "admin@example.test")
        self.committee = login(client, "committee@example.test")
        self.committee2 = login(client, "committee2@example.test")
        self.reviewers = [login(client, f"reviewer{i}@example.test") for i in range(reviewers)]
        body = {"name": "Test Scholarship", "rule_version": "TEST-v1", "budget": "100000.00", "rules": RULES,
                "rubric": RUBRIC, "mask_fields": ["institution"]}
        body.update(sch_overrides)
        r = client.post("/api/v1/scholarships", json=body, headers=self.committee)
        assert r.status_code == 201, r.text
        self.scholarship = r.json()
        self.sid = self.scholarship["id"]
        self.applicants: list[dict[str, Any]] = []

    def applicant(self, n: int | None = None):
        n = len(self.applicants) if n is None else n
        email = f"applicant{n}@example.test"
        uid = self.world.make_user(email, "applicant")
        a = {"id": uid, "email": email, "headers": login(self.client, email)}
        self.applicants.append(a)
        return a

    def submit(self, evidence: dict | None = None, requested: str = "10000.00", applicant=None) -> dict[str, Any]:
        applicant = applicant or self.applicant()
        r = self.client.post(
            "/api/v1/applications",
            json={"scholarship_id": self.sid, "evidence": evidence or GOOD_EVIDENCE, "requested_amount": requested},
            headers=applicant["headers"],
        )
        assert r.status_code == 201, r.text
        return {"id": r.json()["id"], "applicant": applicant}

    def check_eligibility(self, app_id: str) -> str:
        r = self.client.post(
            "/api/v1/p40/eligibility-checks", json={"application_id": app_id, "rule_version": "TEST-v1"},
            headers=self.committee,
        )
        assert r.status_code == 202, r.text
        run_pending_jobs()
        return self.client.get(f"/api/v1/jobs/{r.json()['check_id']}", headers=self.committee).json()["state"]

    def assign(self, app_id: str):
        return self.client.post(f"/api/v1/applications/{app_id}/assign-reviewers", headers=self.committee)

    def score(self, reviewer_idx: int, app_id: str, scores: dict | None = None):
        return self.client.post(
            f"/api/v1/applications/{app_id}/scores",
            json={"scores": scores or {"academic": 8, "need": 7, "statement": 6}},
            headers=self.reviewers[reviewer_idx],
        )

    def reviewer_index(self, reviewer_id: str) -> int:
        return [str(x) for x in self.reviewer_ids].index(str(reviewer_id))

    def reviewed_application(self, requested: str = "10000.00", scores=None, evidence=None) -> str:
        """submit -> eligible -> assigned -> both reviewers score -> reviewed. Returns the application id."""
        app = self.submit(evidence=evidence, requested=requested)
        assert self.check_eligibility(app["id"]) == "succeeded"
        r = self.assign(app["id"])
        assert r.status_code == 200, r.text
        for a in r.json()["assignments"]:
            sr = self.score(self.reviewer_index(a["reviewer_id"]), app["id"], scores)
            assert sr.status_code == 201, sr.text
        return app["id"]

    def snapshot_and_plan(self) -> dict[str, Any]:
        r = self.client.post(f"/api/v1/scholarships/{self.sid}/scores-snapshots", headers=self.committee)
        assert r.status_code == 201, r.text
        snap = r.json()["snapshot_id"]
        r = self.client.post(
            "/api/v1/p40/award-plans", json={"scholarship_id": self.sid, "reviewed_scores_snapshot": snap},
            headers=self.committee,
        )
        assert r.status_code == 202, r.text
        run_pending_jobs()
        job = self.client.get(f"/api/v1/jobs/{r.json()['job_id']}", headers=self.committee).json()
        return {"plan_id": r.json()["plan_id"], "job": job, "snapshot_id": snap}

    def approve_plan(self, plan_id: str, headers=None):
        plan = self.client.get(f"/api/v1/award-plans/{plan_id}", headers=self.committee).json()
        return self.client.post(
            f"/api/v1/award-plans/{plan_id}/approve", json={"expected_version": plan["version"]},
            headers=headers or self.committee,
        )
