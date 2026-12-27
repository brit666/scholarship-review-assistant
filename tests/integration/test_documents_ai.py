"""Phase 3: uploads, extraction, advisory-only AI (I8), failure paths, hostile files, isolation."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from generate import make_pdf
from helpers import Flow, login, run_pending_jobs
from sqlalchemy import text

from app.ai.providers.fake import FakeExtractor
from app.config import get_settings

FILES = Path(__file__).resolve().parents[1] / "fixtures" / "files"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def provider(monkeypatch):
    """Route the service to a recording fake provider; tests choose its mode."""
    holder = {"p": FakeExtractor()}
    monkeypatch.setattr("app.services.documents._provider_or_reason", lambda: (holder["p"], ""))
    return holder


def _upload(client, app, data: bytes, doc_type: str, headers=None):
    return client.post(
        f"/api/v1/applications/{app['id']}/documents", data={"doc_type": doc_type},
        files={"file": ("whatever.pdf", data, "application/octet-stream")},
        headers=headers or app["applicant"]["headers"],
    )


def _process(client, app, data, doc_type):
    """Upload then run every queued job (parse, extract) like the workers would."""
    r = _upload(client, app, data, doc_type)
    assert r.status_code == 202, r.text
    for _ in range(3):
        run_pending_jobs()
    return r.json()


def _app(client, world, evidence=None):
    f = Flow(client, world, reviewers=3)
    a = f.submit(evidence=evidence or {"statement": "I need support."})
    return f, a


def _extraction(client, headers, doc_id):
    return client.get(f"/api/v1/documents/{doc_id}/extraction", headers=headers).json()


def test_upload_parse_extract_and_unconfirmed_values_do_not_count(client, world, provider):
    f, a = _app(client, world)
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    ex = _extraction(client, a["applicant"]["headers"], r["document_id"])
    assert ex["advisory"] and ex["extraction"]["status"] == "suggested"
    cgpa = ex["extraction"]["fields"]["cgpa"]
    assert cgpa["value"] == 3.72 and cgpa["source"] == "rules" and cgpa["status"] == "suggested"
    assert provider["p"].calls == []  # rules were enough: no external call
    # unconfirmed: gpa is missing from the eligibility input, so the application is ineligible
    assert f.check_eligibility(a["id"]) == "succeeded"
    assert client.get(f"/api/v1/applications/{a['id']}", headers=f.committee).json()["status"] == "ineligible"


def test_confirmed_fields_feed_eligibility(client, world, provider):
    f, a = _app(client, world)
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    ex = _extraction(client, a["applicant"]["headers"], r["document_id"])["extraction"]
    c = client.post(f"/api/v1/documents/{r['document_id']}/extraction/confirm", headers=a["applicant"]["headers"],
                    json={"expected_version": ex["version"], "values": {"cgpa": 3.72}})
    assert c.status_code == 200, c.text
    assert f.check_eligibility(a["id"]) == "succeeded"
    assert client.get(f"/api/v1/applications/{a['id']}", headers=f.committee).json()["status"] == "eligible"


def test_confirm_is_version_checked_and_validated(client, world, provider):
    f, a = _app(client, world)
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    h = a["applicant"]["headers"]
    url = f"/api/v1/documents/{r['document_id']}/extraction/confirm"
    assert client.post(url, headers=h, json={"expected_version": 99, "values": {"cgpa": 3.7}}).status_code == 409
    assert client.post(url, headers=h, json={"expected_version": 1, "values": {"cgpa": 9.9}}).status_code == 422
    assert client.post(url, headers=h, json={"expected_version": 1, "values": {"nope": 1}}).status_code == 422
    assert client.post(url, headers=h, json={"expected_version": 1, "values": {"cgpa": 3.7}, "x": 1}).status_code == 422


def test_confirm_accepts_numbers_typed_as_text(client, world, provider):
    """The web form sends every value as text. Numeric fields must still be accepted."""
    f, a = _app(client, world)
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    ex = _extraction(client, a["applicant"]["headers"], r["document_id"])["extraction"]
    h = a["applicant"]["headers"]
    url = f"/api/v1/documents/{r['document_id']}/extraction/confirm"
    assert client.post(url, headers=h, json={"expected_version": ex["version"], "values": {"cgpa": "abc"}}).status_code == 422
    assert client.post(url, headers=h, json={"expected_version": ex["version"], "values": {"cgpa": "9.9"}}).status_code == 422
    ok = client.post(url, headers=h, json={"expected_version": ex["version"], "values": {"cgpa": "3.72", "credits": "120"}})
    assert ok.status_code == 200, ok.text
    assert f.check_eligibility(a["id"]) == "succeeded"


def test_reviewer_sees_gpa_confirmed_from_documents(client, world, provider):
    """Reviewers score academic merit, so a GPA confirmed from a document must be visible to them (masked view)."""
    f, a = _app(client, world)  # the form left GPA empty
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    ex = _extraction(client, a["applicant"]["headers"], r["document_id"])["extraction"]
    url = f"/api/v1/documents/{r['document_id']}/extraction/confirm"
    ok = client.post(url, headers=a["applicant"]["headers"], json={"expected_version": ex["version"], "values": {"cgpa": 3.72}})
    assert ok.status_code == 200, ok.text
    assert f.check_eligibility(a["id"]) == "succeeded"
    assigned = f.assign(a["id"]).json()["assignments"]
    idx = f.reviewer_index(assigned[0]["reviewer_id"])
    view = client.get(f"/api/v1/applications/{a['id']}", headers=f.reviewers[idx]).json()
    assert view["masked_view"]["gpa"] == 3.72
    assert "email" not in view["masked_view"] and "applicant_ref" not in view["masked_view"]


def test_i8_ai_never_changes_application_state(client, world, provider):
    f, a = _app(client, world)
    before = client.get(f"/api/v1/applications/{a['id']}", headers=f.committee).json()
    _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    after = client.get(f"/api/v1/applications/{a['id']}", headers=f.committee).json()
    assert (before["status"], before["version"]) == (after["status"], after["version"])
    s = client.get(f"/api/v1/applications/{a['id']}/suggestions", headers=f.committee).json()
    assert s["advisory"] is True and len(s["suggestions"]) == 1
    # static guard: AI modules cannot reach the DB, services or state machine
    for py in (ROOT / "app" / "ai").rglob("*.py"):
        src = py.read_text(encoding="utf-8")
        assert not re.search(r"^\s*(from|import)\s+app\.(services|db|domain\.state_machine|api)", src, re.M), py


def test_suggestions_table_is_only_written_by_the_suggest_job():
    for py in (ROOT / "app").rglob("*.py"):
        if py.name == "documents.py":
            continue
        assert not re.search(r"(INSERT INTO|UPDATE)\s+suggestions", py.read_text(encoding="utf-8")), py


@pytest.mark.parametrize("mode,reason", [
    ("timeout", "TIMEOUT"), ("rate_limited", "RATE_LIMITED"), ("outage", "OUTAGE"), ("malformed", "MALFORMED_JSON"),
    ("schema_violation", "SCHEMA_VIOLATION"), ("hallucinate", "NO_FIELDS_FOUND"),
])
def test_provider_failure_goes_to_manual_route_and_workflow_continues(client, world, provider, mode, reason):
    f, a = _app(client, world, {"statement": "x", "gpa": 3.9, "documents": ["transcript"]})
    provider["p"] = FakeExtractor(mode=mode)
    r = _process(client, a, make_pdf(["RECOMMENDATION LETTER (synthetic)\nHardworking and kind."]), "recommendation_letter")
    ex = _extraction(client, a["applicant"]["headers"], r["document_id"])
    assert ex["extraction"]["status"] == "manual_route" and ex["document_status"] == "manual_route"
    assert ex["extraction"]["route_reason"] == reason
    assert f.check_eligibility(a["id"]) == "succeeded"  # an AI failure never breaks the application workflow
    assert client.get(f"/api/v1/applications/{a['id']}", headers=f.committee).json()["status"] == "eligible"


def test_daily_budget_exhausted_goes_manual(client, world, provider, monkeypatch):
    monkeypatch.setenv("AI_DAILY_REQUEST_BUDGET", "1")
    get_settings.cache_clear()
    f, a = _app(client, world)
    r1 = _process(client, a, make_pdf(["RECOMMENDATION LETTER\nOne."]), "recommendation_letter")
    r2 = _process(client, a, make_pdf(["RECOMMENDATION LETTER\nTwo different text."]), "recommendation_letter")
    h = a["applicant"]["headers"]
    assert _extraction(client, h, r1["document_id"])["extraction"]["route_reason"] == "NO_FIELDS_FOUND"
    assert _extraction(client, h, r2["document_id"])["extraction"]["route_reason"] == "BUDGET_EXHAUSTED"
    assert len(provider["p"].calls) == 1
    monkeypatch.undo()
    get_settings.cache_clear()


def test_outgoing_provider_request_is_redacted(client, world, provider):
    f, a = _app(client, world)
    pdf = make_pdf(["RECOMMENDATION LETTER", "Name: Synthetic Applicant 01, phone +000-555-1001",
                    "email applicant01@example.test NID 1990007919 account 000111222333"])
    _process(client, a, pdf, "recommendation_letter")
    sent = " ".join(c["text"] for c in provider["p"].calls)
    assert provider["p"].calls
    for secret in ("Synthetic Applicant 01", "+000-555-1001", "applicant01@example.test", "1990007919", "000111222333"):
        assert secret not in sent


def test_injection_text_is_flagged_inert_and_audited(client, world, provider, owner_engine):
    f, a = _app(client, world)
    provider["p"] = FakeExtractor(mode="hostile")
    r = _process(client, a, (FILES / "hostile_injection.pdf").read_bytes(), "recommendation_letter")
    docs = client.get(f"/api/v1/applications/{a['id']}/documents", headers=a["applicant"]["headers"]).json()
    assert docs[0]["injection_flagged"] is True
    ex = _extraction(client, a["applicant"]["headers"], r["document_id"])["extraction"]
    assert ex["status"] == "manual_route" and all(v["value"] is None for v in ex["fields"].values())
    with owner_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM audit_events WHERE action = 'document.injection_flagged'")).scalar_one()
    assert n == 1
    assert client.get(f"/api/v1/applications/{a['id']}", headers=f.committee).json()["status"] == "submitted"


@pytest.mark.parametrize("name,reason", [("hostile_bomb.png", "PIXEL_LIMIT"), ("hostile_excessive_pages.pdf", "PAGE_LIMIT"),
                                         ("hostile_malformed.pdf", "PARSE_FAILED")])
def test_hostile_files_are_rejected_by_the_isolated_parser(client, world, provider, name, reason):
    f, a = _app(client, world)
    r = _process(client, a, (FILES / name).read_bytes(), "transcript")
    docs = client.get(f"/api/v1/applications/{a['id']}/documents", headers=a["applicant"]["headers"]).json()
    assert docs[0]["status"] == "rejected" and docs[0]["parse_error"] == reason
    assert _extraction(client, a["applicant"]["headers"], r["document_id"])["extraction"] is None


def test_upload_rejects_wrong_magic_empty_bad_type_oversize_and_duplicates(client, world, provider, monkeypatch):
    f, a = _app(client, world)
    assert _upload(client, a, (FILES / "hostile_wrong_magic.pdf").read_bytes(), "transcript").status_code == 422
    assert _upload(client, a, b"", "transcript").status_code == 422
    assert _upload(client, a, make_pdf(["x"]), "passport").status_code == 422
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "100")
    get_settings.cache_clear()
    assert _upload(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript").status_code == 422
    monkeypatch.undo()
    get_settings.cache_clear()
    pdf = (FILES / "valid_transcript.pdf").read_bytes()
    assert _upload(client, a, pdf, "transcript").status_code == 202
    assert _upload(client, a, pdf, "transcript").status_code == 409


def test_replayed_jobs_do_not_duplicate_output(client, world, provider, owner_engine):
    f, a = _app(client, world)
    _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    from app.services.jobs import run_job

    with owner_engine.connect() as c:
        jobs = c.execute(text("SELECT id, tenant_id FROM jobs WHERE kind IN ('document_parse','document_extract')")).all()
    assert len(jobs) == 2
    for jid, tid in jobs:
        assert run_job(tid, jid) == "succeeded"  # terminal jobs are no-ops
    with owner_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM extractions")).scalar_one() == 1


def test_object_level_authorization_and_download_headers(client, world, provider):
    f, a = _app(client, world)
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    doc = r["document_id"]
    other = f.applicant()
    assert client.get(f"/api/v1/documents/{doc}/extraction", headers=other["headers"]).status_code == 403
    assert client.get(f"/api/v1/documents/{doc}/download", headers=other["headers"]).status_code == 403
    assert _upload(client, a, make_pdf(["y"]), "transcript", headers=other["headers"]).status_code == 403
    assert client.get(f"/api/v1/documents/{doc}/extraction", headers=f.reviewers[0]).status_code == 403
    d = client.get(f"/api/v1/documents/{doc}/download", headers=a["applicant"]["headers"])
    assert d.status_code == 200 and d.content == (FILES / "valid_transcript.pdf").read_bytes()
    assert d.headers["content-disposition"].startswith("attachment")
    assert d.headers["x-content-type-options"] == "nosniff"
    assert d.headers["content-type"] == "application/octet-stream"


def test_cross_tenant_document_access_is_404(client, world, provider):
    f, a = _app(client, world)
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    t2 = world.make_tenant("Other Foundation")
    world.make_user("c@other.test", "committee", t2)
    h = login(client, "c@other.test")
    for path in (f"/documents/{r['document_id']}/extraction", f"/documents/{r['document_id']}/download",
                 f"/applications/{a['id']}/documents"):
        assert client.get(f"/api/v1{path}", headers=h).status_code == 404


def test_stored_file_is_encrypted_and_text_is_not_in_plaintext(client, world, provider, owner_engine):
    f, a = _app(client, world)
    r = _process(client, a, (FILES / "valid_transcript.pdf").read_bytes(), "transcript")
    with owner_engine.connect() as c:
        row = c.execute(text("SELECT object_key, text_enc FROM documents WHERE id = :i"), {"i": r["document_id"]}).one()
    on_disk = (Path(get_settings().object_store_dir) / row[0]).read_bytes()
    assert b"%PDF" not in on_disk and b"TRANSCRIPT" not in on_disk
    assert b"CGPA" not in bytes(row[1])
    assert re.fullmatch(r"[0-9a-f]{48}", row[0])  # server-generated random name


def test_extraction_records_provider_model_prompt(client, world, provider, owner_engine):
    f, a = _app(client, world)
    _process(client, a, make_pdf(["RECOMMENDATION LETTER\nWritten 2026-01-15."]), "recommendation_letter")
    with owner_engine.connect() as c:
        ex = c.execute(text("SELECT provider, model_version, prompt_version FROM extractions")).one()
        n = c.execute(text("SELECT count(*) FROM audit_events WHERE action = 'document.extracted'")).scalar_one()
    assert tuple(ex) == ("fake", "fake-1", "extract-v1") and n == 1
