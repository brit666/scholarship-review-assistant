"""Documents, advisory extraction and suggestions (CLAUDE.md 11).

Nothing here changes application state (I8). Extracted values only reach eligibility after a human confirms them
(`confirm_extraction`), and then only through `confirmed_evidence`.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from sqlalchemy import text

from app import audit
from app.ai import suggester
from app.ai.extraction import Cache, run_pipeline
from app.ai.injection import find_injection
from app.ai.prompts import DOC_TYPES, FIELD_SPECS, PROMPT_VERSION
from app.ai.providers import get_provider
from app.ai.providers.base import ProviderError
from app.ai.validate import check_value
from app.config import get_settings
from app.db import Ctx, tenant_ctx
from app.errors import Conflict, Forbidden, InvalidInput, NotFound, StaleVersion
from app.files import store
from app.files.parsing import Limits, parse_isolated
from app.files.validation import ALLOWED_MIME, validate_upload
from app.security.crypto import sha256_hex
from app.services.common import get_application, seal, unseal
from app.services.jobs import create_job

log = logging.getLogger(__name__)

# Confirmed document fields that feed eligibility, mapped to the evidence field names rules use.
EXTRACTION_TO_EVIDENCE = {"cgpa": "gpa", "annual_income": "family_income"}
MAX_DOCS_PER_APPLICATION = 12


# ---------------------------------------------------------------- upload
def _can_access(ctx: Ctx, application: dict[str, Any]) -> None:
    if ctx.role == "committee":
        return
    if ctx.role == "applicant" and application["applicant_user_id"] == ctx.actor:
        return
    raise Forbidden("You cannot access this application's documents.")


def upload(ctx: Ctx, application_id: uuid.UUID, doc_type: str, data: bytes) -> dict[str, Any]:
    s = get_settings()
    app = get_application(ctx, application_id)
    if ctx.role != "applicant" or app["applicant_user_id"] != ctx.actor:
        raise Forbidden("Only the applicant can upload documents to their application.")
    if doc_type not in DOC_TYPES:
        raise InvalidInput(f"document type must be one of: {', '.join(DOC_TYPES)}")
    if app["status"] != "submitted":
        raise Conflict("Documents can only be added before the application is validated.")
    mime = validate_upload(data, s.max_upload_bytes)
    count = ctx.conn.execute(
        text("SELECT count(*) FROM documents WHERE application_id = :a AND tenant_id = :t"),
        {"a": application_id, "t": ctx.tenant_id}).scalar_one()
    if count >= MAX_DOCS_PER_APPLICATION:
        raise Conflict("Too many documents for this application.")
    digest = sha256_hex(data)
    dup = ctx.conn.execute(
        text("SELECT id FROM documents WHERE application_id = :a AND tenant_id = :t AND sha256 = :h"),
        {"a": application_id, "t": ctx.tenant_id, "h": digest}).first()
    if dup is not None:
        raise Conflict("This file was already uploaded for this application.", document_id=str(dup[0]))
    doc_id = uuid.uuid4()
    key = store.put(ctx.tenant_id, doc_id, data)
    ctx.conn.execute(
        text("INSERT INTO documents (id, tenant_id, actor, application_id, object_key, sha256, mime, size_bytes,"
             " status, doc_type, uploaded_by) VALUES (:i, :t, :a, :app, :k, :h, :m, :n, 'uploaded', :d, :a)"),
        {"i": doc_id, "t": ctx.tenant_id, "a": ctx.actor, "app": application_id, "k": key, "h": digest, "m": mime,
         "n": len(data), "d": doc_type})
    audit.write(ctx, "document.upload", "document", doc_id, None, {"doc_type": doc_type, "mime": mime})
    job = create_job(ctx, "document_parse", str(doc_id), {}, None, auto_key=f"document_parse:{doc_id}")
    return {"document_id": str(doc_id), "status": "uploaded", "job_id": job["job_id"], "mime": mime}


# ---------------------------------------------------------------- parse job (parse worker: no internet)
def _doc(ctx: Ctx, doc_id: uuid.UUID, lock: bool = False) -> dict[str, Any]:
    row = ctx.conn.execute(
        text("SELECT * FROM documents WHERE id = :i AND tenant_id = :t" + (" FOR UPDATE" if lock else "")),
        {"i": doc_id, "t": ctx.tenant_id}).mappings().first()
    if row is None:
        raise NotFound("Document not found.")
    return dict(row)


def run_parse(ctx: Ctx, job: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    doc_id = uuid.UUID(job["input_ref"])
    doc = _doc(ctx, doc_id, lock=True)
    if doc["status"] != "uploaded":  # replay: report what is stored, change nothing
        return {"document_id": str(doc_id), "status": doc["status"]}
    data = store.get(ctx.tenant_id, doc_id, doc["object_key"])
    res = parse_isolated(data, doc["mime"], Limits(s.max_pdf_pages, s.max_image_pixels, s.ocr_enabled))
    if not res.ok:
        ctx.conn.execute(
            text("UPDATE documents SET status = 'rejected', parse_error = :e, version = version + 1"
                 " WHERE id = :i AND tenant_id = :t"), {"e": res.error, "i": doc_id, "t": ctx.tenant_id})
        audit.write(ctx, "document.rejected", "document", doc_id, None, {"reason": res.error})
        return {"document_id": str(doc_id), "status": "rejected", "reason": res.error}
    flags = find_injection(res.text)
    ctx.conn.execute(
        text("UPDATE documents SET status = 'parsed', page_count = :p, text_enc = :x,"
             " injection_flags = CAST(:f AS jsonb), version = version + 1 WHERE id = :i AND tenant_id = :t"),
        {"p": res.page_count, "x": seal(ctx, "document_text", doc_id, res.text), "f": json.dumps(flags),
         "i": doc_id, "t": ctx.tenant_id})
    if flags:
        audit.write(ctx, "document.injection_flagged", "document", doc_id, None, {"matches": len(flags)})
    nxt = create_job(ctx, "document_extract", str(doc_id), {}, None, auto_key=f"document_extract:{doc_id}")
    return {"document_id": str(doc_id), "status": "parsed", "next_job_id": nxt["job_id"]}


# ---------------------------------------------------------------- extraction job (ai worker)
class _DbCache(Cache):
    def __init__(self, ctx: Ctx) -> None:
        self._ctx = ctx

    def get(self, key: str) -> dict[str, Any] | None:
        row = self._ctx.conn.execute(
            text("SELECT result FROM ai_cache WHERE tenant_id = :t AND cache_key = :k"),
            {"t": self._ctx.tenant_id, "k": key}).first()
        return dict(row[0]) if row else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        self._ctx.conn.execute(
            text("INSERT INTO ai_cache (tenant_id, cache_key, result) VALUES (:t, :k, CAST(:r AS jsonb))"
                 " ON CONFLICT DO NOTHING"), {"t": self._ctx.tenant_id, "k": key, "r": json.dumps(value)})


def consume_budget(tenant_id: uuid.UUID) -> bool:
    """Atomically count one provider request against today's budget, in its OWN committed transaction so a job
    rollback cannot refund a call that was really made. False means the daily budget is exhausted."""
    with tenant_ctx(tenant_id, None, "system") as c:
        row = c.conn.execute(
            text("INSERT INTO ai_usage (tenant_id, day, requests) VALUES (:t, (now() AT TIME ZONE 'utc')::date, 1)"
                 " ON CONFLICT (tenant_id, day) DO UPDATE SET requests = ai_usage.requests + 1"
                 " WHERE ai_usage.requests < :b RETURNING requests"),
            {"t": tenant_id, "b": get_settings().ai_daily_request_budget}).first()
    return row is not None


def _provider_or_reason() -> tuple[Any, str]:
    try:
        return get_provider(get_settings()), ""
    except ProviderError as exc:
        return None, exc.code


def run_extract(ctx: Ctx, job: dict[str, Any]) -> dict[str, Any]:
    s = get_settings()
    doc_id = uuid.UUID(job["input_ref"])
    doc = _doc(ctx, doc_id, lock=True)
    if doc["status"] not in ("parsed",):  # replay or rejected: nothing to do
        return {"document_id": str(doc_id), "status": doc["status"]}
    plain = unseal(ctx, "document_text", doc_id, doc["text_enc"])
    provider, why = _provider_or_reason()
    if not plain.strip() and not s.ocr_enabled:
        outcome = run_pipeline(doc["doc_type"], "", None, threshold=s.ai_confidence_threshold)
        outcome.route_reason = "OCR_DISABLED"
    else:
        outcome = run_pipeline(
            doc["doc_type"], plain, provider, threshold=s.ai_confidence_threshold, max_input_chars=s.ai_max_input_chars,
            cache=_DbCache(ctx), consume_budget=lambda: consume_budget(ctx.tenant_id))
        if why and not outcome.route_reason:
            outcome.route_reason = why
        elif why and outcome.route_reason == "NO_PROVIDER":
            outcome.route_reason = why
    fields, confidence, spans = outcome.to_columns()
    status = outcome.status
    ctx.conn.execute(
        text("INSERT INTO extractions (tenant_id, actor, document_id, fields, confidence, source_spans, model_version,"
             " status, provider, prompt_version, route_reason, injection_flags)"
             " VALUES (:t, :a, :d, CAST(:f AS jsonb), CAST(:c AS jsonb), CAST(:s AS jsonb), :m, :st, :p, :pv, :r,"
             " CAST(:fl AS jsonb)) ON CONFLICT (tenant_id, document_id) DO NOTHING"),
        {"t": ctx.tenant_id, "a": ctx.actor, "d": doc_id, "f": json.dumps(fields), "c": json.dumps(confidence),
         "s": json.dumps(spans), "m": outcome.model, "st": status, "p": outcome.provider, "pv": outcome.prompt_version,
         "r": outcome.route_reason or None, "fl": json.dumps(outcome.injection_flags)})
    ctx.conn.execute(
        text("UPDATE documents SET status = :s, version = version + 1 WHERE id = :i AND tenant_id = :t"),
        {"s": "extracted" if status == "suggested" else "manual_route", "i": doc_id, "t": ctx.tenant_id})
    # no document text and no model output body in the audit trail (section 11.4)
    audit.write(ctx, "document.extracted", "document", doc_id, None, {
        "provider": outcome.provider, "model": outcome.model, "prompt_version": outcome.prompt_version,
        "status": status, "route_reason": outcome.route_reason, "llm_called": outcome.llm_called,
        "cache_hit": outcome.cache_hit, "latency_ms": outcome.latency_ms, "tokens_in": outcome.tokens_in,
        "tokens_out": outcome.tokens_out, "injection_flagged": bool(outcome.injection_flags)})
    return {"document_id": str(doc_id), "status": status, "route_reason": outcome.route_reason}


# ---------------------------------------------------------------- reading and confirming
def list_documents(ctx: Ctx, application_id: uuid.UUID) -> list[dict[str, Any]]:
    app = get_application(ctx, application_id)
    _can_access(ctx, app)
    rows = ctx.conn.execute(
        text("SELECT d.id, d.doc_type, d.mime, d.size_bytes, d.page_count, d.status, d.parse_error, d.injection_flags,"
             " d.version, e.status AS ex_status FROM documents d LEFT JOIN extractions e"
             " ON e.document_id = d.id AND e.tenant_id = d.tenant_id"
             " WHERE d.application_id = :a AND d.tenant_id = :t ORDER BY d.created_at"),
        {"a": application_id, "t": ctx.tenant_id}).mappings().all()
    return [{"id": str(r["id"]), "doc_type": r["doc_type"], "mime": r["mime"], "size_bytes": r["size_bytes"],
             "page_count": r["page_count"], "status": r["status"], "parse_error": r["parse_error"],
             "injection_flagged": bool(r["injection_flags"]), "extraction_status": r["ex_status"]} for r in rows]


def get_extraction(ctx: Ctx, document_id: uuid.UUID) -> dict[str, Any]:
    doc = _doc(ctx, document_id)
    _can_access(ctx, get_application(ctx, doc["application_id"]))
    ex = ctx.conn.execute(
        text("SELECT * FROM extractions WHERE document_id = :d AND tenant_id = :t"),
        {"d": document_id, "t": ctx.tenant_id}).mappings().first()
    if ex is None:
        return {"document_id": str(document_id), "document_status": doc["status"], "extraction": None}
    audit.write(ctx, "extraction.read", "document", document_id)  # financial/need-based data: sensitive read
    return {
        "advisory": True, "document_id": str(document_id), "document_status": doc["status"],
        "extraction": {
            "version": ex["version"], "status": ex["status"], "fields": ex["fields"], "confidence": ex["confidence"],
            "source_spans": ex["source_spans"], "provider": ex["provider"], "model_version": ex["model_version"],
            "prompt_version": ex["prompt_version"], "route_reason": ex["route_reason"],
            "injection_flagged": bool(ex["injection_flags"]), "fields_allowed": list(FIELD_SPECS[doc["doc_type"]]),
        },
    }


def _coerce_numeric(doc_type: str, field: str, value: Any) -> Any:
    """Web forms send numbers as text. Turn text into a number for number/integer fields only.

    Text that is not a plain number is returned unchanged and then fails validation as before."""
    if isinstance(value, str) and FIELD_SPECS[doc_type][field]["type"] in ("number", "integer"):
        try:
            return float(value.strip())
        except ValueError:
            return value
    return value


def confirm_extraction(ctx: Ctx, document_id: uuid.UUID, values: dict[str, Any], expected_version: int) -> dict[str, Any]:
    """A human confirms or manually enters field values. This is the only way extracted data becomes usable (I8)."""
    doc = _doc(ctx, document_id)
    _can_access(ctx, get_application(ctx, doc["application_id"]))
    if get_application(ctx, doc["application_id"])["status"] != "submitted":
        raise Conflict("Fields can only be confirmed before the application is validated.")
    ex = ctx.conn.execute(
        text("SELECT * FROM extractions WHERE document_id = :d AND tenant_id = :t FOR UPDATE"),
        {"d": document_id, "t": ctx.tenant_id}).mappings().first()
    if ex is None:
        raise NotFound("This document has no extraction yet.")
    if ex["version"] != expected_version:
        raise StaleVersion(ex["version"])
    allowed = FIELD_SPECS[doc["doc_type"]]
    if not values or set(values) - set(allowed):
        raise InvalidInput(f"values must be a non-empty subset of: {', '.join(allowed)}")
    fields = dict(ex["fields"])
    for name, value in values.items():
        checked = check_value(doc["doc_type"], name, _coerce_numeric(doc["doc_type"], name, value))
        if not checked.ok:
            raise InvalidInput(f"{name}: not a valid value ({checked.reason}).")
        prior = fields.get(name, {})
        fields[name] = {**prior, "value": checked.value, "status": "confirmed",
                        "entered_manually": prior.get("value") != checked.value, "confirmed_by": str(ctx.actor)}
    updated = ctx.conn.execute(
        text("UPDATE extractions SET fields = CAST(:f AS jsonb), status = 'confirmed', confirmed_by = :u,"
             " confirmed_at = now(), version = version + 1 WHERE id = :i AND tenant_id = :t AND version = :v"
             " RETURNING version"),
        {"f": json.dumps(fields), "u": ctx.actor, "i": ex["id"], "t": ctx.tenant_id, "v": expected_version}).first()
    if updated is None:
        raise StaleVersion(ex["version"])
    audit.write(ctx, "extraction.confirmed", "document", document_id, {"version": expected_version},
                {"version": updated[0], "fields": sorted(values)})
    return {"document_id": str(document_id), "version": updated[0], "confirmed": sorted(values)}


def confirmed_evidence(ctx: Ctx, application_id: uuid.UUID, evidence: dict[str, Any]) -> dict[str, Any]:
    """The eligibility input: manual evidence, plus CONFIRMED document fields for keys the applicant left empty,
    plus the types of accepted documents. Suggested/unconfirmed values never appear here (I8, I9)."""
    merged = dict(evidence)
    rows = ctx.conn.execute(
        text("SELECT d.doc_type, d.status, e.fields FROM documents d LEFT JOIN extractions e"
             " ON e.document_id = d.id AND e.tenant_id = d.tenant_id"
             " WHERE d.application_id = :a AND d.tenant_id = :t ORDER BY d.created_at"),
        {"a": application_id, "t": ctx.tenant_id}).mappings().all()
    docs = list(merged.get("documents") or []) if isinstance(merged.get("documents"), list) else []
    for r in rows:
        if r["status"] in ("parsed", "extracted", "manual_route") and r["doc_type"] not in docs:
            docs.append(r["doc_type"])
        for name, f in (r["fields"] or {}).items():
            target = EXTRACTION_TO_EVIDENCE.get(name)
            if target and f.get("status") == "confirmed" and merged.get(target) in (None, ""):
                merged[target] = f["value"]
    merged["documents"] = docs
    return merged


def pending_documents(ctx: Ctx, application_id: uuid.UUID) -> int:
    return int(ctx.conn.execute(
        text("SELECT count(*) FROM documents WHERE application_id = :a AND tenant_id = :t AND status = 'uploaded'"),
        {"a": application_id, "t": ctx.tenant_id}).scalar_one())


def download(ctx: Ctx, document_id: uuid.UUID) -> tuple[bytes, str]:
    doc = _doc(ctx, document_id)
    _can_access(ctx, get_application(ctx, doc["application_id"]))
    audit.write(ctx, "document.download", "document", document_id)
    return store.get(ctx.tenant_id, document_id, doc["object_key"]), doc["mime"]


# ---------------------------------------------------------------- suggestions (advisory)
def request_suggestion(ctx: Ctx, application_id: uuid.UUID) -> None:
    create_job(ctx, "suggest", str(application_id), {}, None, auto_key=f"suggest:{application_id}")


_artifact: dict[str, Any] | None = None
_artifact_loaded = False


def _get_artifact() -> dict[str, Any] | None:
    global _artifact, _artifact_loaded
    if not _artifact_loaded:
        _artifact, _artifact_loaded = suggester.load(get_settings().suggester_model_path), True
    return _artifact


def run_suggest(ctx: Ctx, job: dict[str, Any]) -> dict[str, Any]:
    """Writes ONLY to `suggestions`. No code path from here to a state transition (I8)."""
    s = get_settings()
    app_id = uuid.UUID(job["input_ref"])
    app = get_application(ctx, app_id)
    evidence = unseal(ctx, "application_evidence", app_id, app["evidence_enc"])
    statement = evidence.get("statement") if isinstance(evidence, dict) else None
    sug = suggester.suggest(_get_artifact(), statement if isinstance(statement, str) else "", s.ai_confidence_threshold)
    ctx.conn.execute(
        text("INSERT INTO suggestions (tenant_id, actor, application_id, category, priority, confidence, model_version,"
             " status) VALUES (:t, :a, :app, :c, :p, :conf, :m, :s) ON CONFLICT (tenant_id, application_id) DO NOTHING"),
        {"t": ctx.tenant_id, "a": ctx.actor, "app": app_id, "c": sug.category, "p": sug.priority,
         "conf": sug.confidence, "m": sug.model_version, "s": sug.status})
    audit.write(ctx, "suggestion.created", "application", app_id, None,
                {"model_version": sug.model_version, "status": sug.status})
    return {"application_id": str(app_id), "status": sug.status}


_ = (ALLOWED_MIME, PROMPT_VERSION)
