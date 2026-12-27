#!/usr/bin/env python3
"""Load SAMPLE data through the app's own API so you have something to click through.

Optional. Run it by hand; nothing in the stack runs it automatically. Safe to run twice: users,
the scholarship and applications that already exist are skipped.

What it creates (all invented, clearly labelled as samples):
  - 1 committee user, 5 reviewers, 10 applicants (password: --password)
  - 1 scholarship (budget 100000) with sample rules and rubric, marked SAMPLE-NOT-APPROVED
  - 8 applications: 5 eligible, 3 ineligible (low GPA, high income, missing transcript)
  - 1 declared reviewer conflict
  - reviewer assignments and signed scores for the eligible applications (one with a big disagreement)
  - with --documents: 2 more applications with uploaded files waiting for AI extraction

It stops before the award plan so you can do that step yourself as the committee.

Run (inside the running stack, works for dev and production compose files):
    docker compose run --rm api python scripts/seed_sample.py --base-url http://api:8000
or from your machine against the dev stack:
    python scripts/seed_sample.py --base-url http://localhost:8000 --admin-email you@x.org --admin-password '...'
The admin email and password default to ADMIN_EMAIL / ADMIN_PASSWORD from the environment.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx

SCHOLARSHIP_NAME = "Sample Merit Scholarship"
RULE_VERSION = "SAMPLE-NOT-APPROVED-v1"
STATEMENT = "My family income is limited, so this scholarship would help me continue my studies."

RULES: dict[str, Any] = {
    "allocation_policy": "stop_at_first_unfit",
    "cap_per_award": "25000.00",
    "rules": [
        {"id": "gpa_min", "type": "min", "field": "gpa", "value": 3.5, "message": "GPA must be at least 3.5"},
        {"id": "income_max", "type": "max", "field": "family_income", "value": 600000,
         "message": "Family income too high"},
        {"id": "doc_transcript", "type": "required_document", "document": "transcript",
         "message": "Transcript required"},
    ],
}
# Descriptions and bands below are EXAMPLE WORDING. A real committee must replace them.
RUBRIC: dict[str, Any] = {
    "criteria": [
        {
            "id": "academic", "min": 0, "max": 10, "weight": 0.4,
            "description": "EXAMPLE WORDING, REPLACE: academic record and achievement.",
            "bands": [
                {"from": 0, "to": 3, "text": "Weak academic record, below the applicant pool"},
                {"from": 4, "to": 6, "text": "Average academic record, middle of the applicant pool"},
                {"from": 7, "to": 10, "text": "Strong academic record, top of the applicant pool"},
            ],
        },
        {
            "id": "need", "min": 0, "max": 10, "weight": 0.4,
            "description": "EXAMPLE WORDING, REPLACE: documented financial need.",
            "bands": [
                {"from": 0, "to": 3, "text": "Little or no evident financial need"},
                {"from": 4, "to": 6, "text": "Some financial need, partly documented"},
                {"from": 7, "to": 10, "text": "Clear, well-documented financial need"},
            ],
        },
        {
            "id": "statement", "min": 0, "max": 10, "weight": 0.2,
            "description": "EXAMPLE WORDING, REPLACE: quality of the personal statement.",
            "bands": [
                {"from": 0, "to": 3, "text": "Vague, unsupported or off-topic"},
                {"from": 4, "to": 6, "text": "Partly specific, some arguments unsupported"},
                {"from": 7, "to": 10, "text": "Specific, credible, well argued"},
            ],
        },
    ],
    "disagreement_threshold": 2.0,
    "version": "rubric-sample-1",
}
MASK = ["name", "photo", "phone", "email", "national_id", "address", "institution"]

# (gpa, family_income, has_transcript) for applicants 1..8
APPLICANTS = [
    (3.92, 180000, True), (3.75, 420000, True), (3.61, 310000, True), (3.55, 550000, True),
    (3.84, 260000, True), (3.30, 200000, True), (3.80, 900000, True), (3.70, 250000, False),
]
REVIEWERS = 5


class Seeder:
    def __init__(self, base_url: str, password: str) -> None:
        self.http = httpx.Client(base_url=base_url.rstrip("/") + "/api/v1", timeout=60)
        self.password = password

    def call(self, method: str, path: str, token: str | None = None, ok: tuple[int, ...] = (200, 201, 202),
             **kw: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        r = self.http.request(method, path, headers=headers, **kw)
        if r.status_code not in ok:
            raise SystemExit(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r

    def login(self, email: str, password: str | None = None) -> str:
        r = self.call("POST", "/auth/login", json={"email": email, "password": password or self.password})
        return str(r.json()["token"])

    def wait_job(self, token: str, job_id: str, what: str) -> dict[str, Any]:
        for _ in range(60):
            j = self.call("GET", f"/jobs/{job_id}", token).json()
            if j.get("state") not in ("queued", "running", "pending", "retrying"):
                return dict(j)
            time.sleep(1)
        raise SystemExit(f"{what}: job {job_id} did not finish in 60 s. Are the workers and beat running?")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default=os.environ.get("SEED_API_URL", "http://localhost:8000"))
    ap.add_argument("--admin-email", default=os.environ.get("ADMIN_EMAIL", ""))
    ap.add_argument("--admin-password", default=os.environ.get("ADMIN_PASSWORD", ""))
    ap.add_argument("--password", default="Sample-Passw0rd!", help="password for every sample user (12+ chars)")
    ap.add_argument("--documents", action="store_true",
                    help="also upload sample files for 2 applications (needs tests/fixtures/files; AI needs your key)")
    a = ap.parse_args()
    if not a.admin_email or not a.admin_password:
        sys.exit("Give --admin-email and --admin-password (or set ADMIN_EMAIL / ADMIN_PASSWORD).")

    s = Seeder(a.base_url, a.password)
    admin = s.login(a.admin_email, a.admin_password)

    # ---- users (admin) ----
    committee_email = "committee@sample.test"
    reviewer_emails = [f"reviewer{i}@sample.test" for i in range(1, REVIEWERS + 1)]
    applicant_emails = [f"applicant{i:02d}@sample.test" for i in range(1, 11)]
    wanted = [(committee_email, "committee")] + [(e, "reviewer") for e in reviewer_emails] \
        + [(e, "applicant") for e in applicant_emails]
    existing = {u["email"]: u for u in s.call("GET", "/users", admin).json()}
    for email, role in wanted:
        if email not in existing:
            s.call("POST", "/users", admin, json={"email": email, "password": a.password, "role": role})
    users = {u["email"]: u for u in s.call("GET", "/users", admin).json()}
    print(f"users ready: 1 committee, {REVIEWERS} reviewers, {len(applicant_emails)} applicants")

    # ---- scholarship (committee) ----
    committee = s.login(committee_email)
    schol = next((x for x in s.call("GET", "/scholarships", committee).json() if x["name"] == SCHOLARSHIP_NAME), None)
    if schol is None:
        schol = s.call("POST", "/scholarships", committee, json={
            "name": SCHOLARSHIP_NAME, "rule_version": RULE_VERSION, "budget": "100000.00",
            "rules": RULES, "rubric": RUBRIC, "mask_fields": MASK}).json()
    sid = schol["id"]
    print(f"scholarship ready: {SCHOLARSHIP_NAME} (budget 100000)")

    # ---- applications (each applicant logs in) ----
    app_ids: list[str] = []
    for i, (gpa, income, has_tr) in enumerate(APPLICANTS, start=1):
        email = f"applicant{i:02d}@sample.test"
        tok = s.login(email)
        mine = [x for x in s.call("GET", "/applications", tok, params={"scholarship_id": sid}).json()]
        if mine:
            app_ids.append(mine[0]["id"])
            continue
        evidence = {
            "name": f"Sample Applicant {i:02d}", "email": email, "phone": f"+000-555-10{i:02d}",
            "national_id": f"19900001{i:02d}", "photo": f"photo_{i:02d}.png",
            "institution": f"Sample College {i}", "address": {"line1": f"{i} Example Road", "district": "Alpha"},
            "district": "Alpha", "program": "STEM", "gpa": gpa, "family_income": income,
            "documents": ["transcript", "income_certificate"] if has_tr else ["income_certificate"],
            "statement": STATEMENT,
        }
        r = s.call("POST", "/applications", tok, json={
            "scholarship_id": sid, "evidence": evidence, "requested_amount": "25000.00"})
        app_ids.append(r.json()["id"])
    print(f"applications ready: {len(app_ids)}")

    # ---- one declared conflict: reviewer1 vs applicant 3 ----
    ap3 = s.login("applicant03@sample.test")
    ap3_ref = s.call("GET", "/auth/me", ap3).json()["user_id"]
    have = s.call("GET", "/conflicts", committee).json()
    r1 = users["reviewer1@sample.test"]["id"]
    if not any(c.get("reviewer_id") == r1 and c.get("applicant_ref") == ap3_ref for c in have):
        s.call("POST", "/conflicts", committee, json={
            "reviewer_id": r1, "applicant_ref": ap3_ref, "reason": "sample: declared family relation"})

    # ---- eligibility checks (background jobs) ----
    results: dict[str, str] = {}
    for aid in app_ids:
        view = s.call("GET", f"/applications/{aid}", committee).json()
        if view["status"] == "submitted":
            job = s.call("POST", "/p40/eligibility-checks", committee,
                         json={"application_id": aid, "rule_version": RULE_VERSION}).json()["job_id"]
            j = s.wait_job(committee, job, "eligibility check")
            if j.get("state") != "succeeded" and j.get("state") != "done":
                print(f"  note: eligibility job for {aid[:8]} ended as {j.get('state')} {j.get('error_code') or ''}")
        results[aid] = s.call("GET", f"/applications/{aid}", committee).json()["status"]
    eligible = [a_ for a_, st in results.items() if st == "eligible" or st in ("assigned", "under_review", "reviewed")]
    print(f"eligibility done: {len(eligible)} eligible, {len(results) - len(eligible)} not eligible")

    # ---- assign reviewers (solver skips the conflicted reviewer) ----
    for aid in app_ids:
        view = s.call("GET", f"/applications/{aid}", committee).json()
        if view["status"] == "eligible":
            s.call("POST", f"/applications/{aid}/assign-reviewers", committee)

    # ---- reviewers score what they were assigned ----
    n = 0
    for ri, email in enumerate(reviewer_emails, start=1):
        tok = s.login(email)
        for k, item in enumerate(s.call("GET", "/applications", tok, params={"scholarship_id": sid}).json()):
            if item.get("my_score_submitted") or item.get("scored"):
                continue
            base = 6 + ((ri + k) % 3)
            scores = {"academic": base + 1, "need": base, "statement": base - 1}
            if k == 0 and ri % 2 == 0:  # one application gets a wide disagreement on purpose
                scores = {"academic": 3, "need": 4, "statement": 3}
            r = s.http.post(f"/applications/{item['id']}/scores", json={"scores": scores},
                            headers={"Authorization": f"Bearer {tok}"})
            if r.status_code in (200, 201):
                n += 1
    print(f"scores submitted: {n}")

    # ---- optional: uploads waiting for AI extraction ----
    if a.documents:
        files = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "files"
        if not files.is_dir():
            print("--documents: tests/fixtures/files not found here, skipped.")
        else:
            for i in (9, 10):
                tok = s.login(f"applicant{i:02d}@sample.test")
                if s.call("GET", "/applications", tok, params={"scholarship_id": sid}).json():
                    continue
                aid = s.call("POST", "/applications", tok, json={
                    "scholarship_id": sid, "requested_amount": "20000.00",
                    "evidence": {"name": f"Sample Applicant {i:02d}", "program": "STEM"}}).json()["id"]
                for doc_type, fn in (("transcript", "valid_transcript.pdf"),
                                     ("income_certificate", "valid_income_certificate.pdf")):
                    with (files / fn).open("rb") as fh:
                        s.call("POST", f"/applications/{aid}/documents", tok, data={"doc_type": doc_type},
                               files={"file": (fn, fh, "application/pdf")})
            print("document applications ready: log in as applicant09/applicant10 to see AI extraction")

    print("\nDone. Log in with these (password for all:", a.password + ")")
    print("  committee:  ", committee_email)
    print("  reviewers:  ", ", ".join(reviewer_emails))
    print("  applicants: applicant01@sample.test ... applicant10@sample.test")
    print("Next: as committee, create a score snapshot, then an award plan, approve it, and publish.")


if __name__ == "__main__":
    main()
