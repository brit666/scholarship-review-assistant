"""Extraction pipeline: text -> rules -> LLM (redacted, only for missing fields) -> validate -> store as `suggested`.

Pure orchestration: the cache, the daily budget and the provider are injected. Nothing here changes application state
(I8). Every failure ends in the manual route, never in an exception that would break the workflow.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.ai.injection import find_injection
from app.ai.prompts import DOC_TYPES, FIELD_SPECS, LLM_EXCLUDED_FIELDS, PROMPT_VERSION, json_schema
from app.ai.providers.base import Extractor, ProviderError
from app.ai.redaction import redact
from app.ai.rules import extract_by_rules
from app.ai.textnorm import normalize
from app.ai.validate import SchemaViolation, check_shape, check_value, compute_confidence, find_span

RULES_CONFIDENCE = 0.95


@dataclass
class FieldResult:
    value: Any
    confidence: float
    source: str  # rules | llm | none
    status: str  # suggested | manual
    span: dict[str, Any] = field(default_factory=dict)
    reason: str = ""


@dataclass
class Outcome:
    doc_type: str
    fields: dict[str, FieldResult]
    status: str  # suggested | manual_route
    route_reason: str  # "" when at least one field is suggested without trouble
    provider: str
    model: str
    prompt_version: str
    injection_flags: list[str]
    llm_called: bool = False
    cache_hit: bool = False
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: int | None = None

    def to_columns(self) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        fields = {
            n: {"value": f.value, "status": f.status, "source": f.source, "provider": self.provider,
                "model_version": self.model, "prompt_version": self.prompt_version, "reason": f.reason}
            for n, f in self.fields.items()
        }
        return fields, {n: f.confidence for n, f in self.fields.items()}, {n: f.span for n, f in self.fields.items()}


class Cache:
    """Interface only; the service supplies a DB-backed implementation."""

    def get(self, key: str) -> dict[str, Any] | None:  # pragma: no cover - interface
        return None

    def put(self, key: str, value: dict[str, Any]) -> None:  # pragma: no cover - interface
        return None


def cache_key(redacted_text: str, prompt_version: str, model: str) -> str:
    return hashlib.sha256("\x1f".join((redacted_text, prompt_version, model)).encode()).hexdigest()


def run_pipeline(
    doc_type: str,
    text: str,
    provider: Extractor | None,
    *,
    threshold: float,
    max_input_chars: int = 12000,
    cache: Cache | None = None,
    consume_budget: Callable[[], bool] | None = None,
) -> Outcome:
    if doc_type not in DOC_TYPES:
        raise ValueError(f"unknown document type {doc_type!r}")
    specs = FIELD_SPECS[doc_type]
    norm = normalize(text)
    flags = find_injection(norm)
    pname, pmodel = (provider.name, provider.model) if provider else ("none", "none")
    out = Outcome(doc_type, {}, "manual_route", "", pname, pmodel, PROMPT_VERSION, flags)

    for name, hit in extract_by_rules(doc_type, norm).items():
        out.fields[name] = FieldResult(hit.value, RULES_CONFIDENCE, "rules", "suggested",
                                       {"match": "exact", "offset": hit.offset, "length": hit.length})
        out.provider, out.model = "rules", "rules"  # replaced below if the LLM adds fields

    missing = [f for f in specs if f not in out.fields and f not in LLM_EXCLUDED_FIELDS]
    llm_reason = ""
    if missing:
        llm_reason = _llm_fill(out, doc_type, norm, missing, provider, threshold, max_input_chars, cache, consume_budget)
    for name in specs:
        if name not in out.fields:
            out.fields[name] = FieldResult(None, 0.0, "none", "manual", reason="not_found")

    # the rules provider label only stands if the LLM contributed nothing
    out.provider, out.model = (pname, pmodel) if out.llm_called or out.cache_hit else (
        ("rules", "rules") if any(f.source == "rules" for f in out.fields.values()) else (pname, pmodel))
    suggested = [f for f in out.fields.values() if f.status == "suggested"]
    out.status = "suggested" if suggested else "manual_route"
    out.route_reason = llm_reason if not suggested else ""
    if not suggested and not out.route_reason:
        out.route_reason = "NO_FIELDS_FOUND"
    out.prompt_version = PROMPT_VERSION
    return out


def _llm_fill(
    out: Outcome, doc_type: str, norm: str, missing: list[str], provider: Extractor | None, threshold: float,
    max_chars: int, cache: Cache | None, consume_budget: Callable[[], bool] | None,
) -> str:
    if provider is None:
        return "NO_PROVIDER"
    redacted = redact(norm[:max_chars]).text  # ONLY redacted text may leave the process
    key = cache_key(redacted, PROMPT_VERSION, provider.model)
    raw: dict[str, Any] | None = cache.get(key) if cache else None
    if raw is not None:
        out.cache_hit = True
    else:
        if consume_budget is not None and not consume_budget():
            return "BUDGET_EXHAUSTED"
        try:
            res = provider.extract(doc_type, redacted, json_schema(doc_type, missing), PROMPT_VERSION)
        except ProviderError as exc:
            return exc.code
        except Exception:  # an adapter bug must not break the workflow
            return "PROVIDER_ERROR"
        out.llm_called = True
        out.tokens_in, out.tokens_out, out.latency_ms = res.tokens_in, res.tokens_out, res.latency_ms
        raw = res.data
        try:
            check_shape(raw, missing)
        except SchemaViolation:
            return "SCHEMA_VIOLATION"
        if cache:
            cache.put(key, raw)
    try:
        check_shape(raw, missing)
    except SchemaViolation:
        return "SCHEMA_VIOLATION"
    for name in missing:
        value = raw.get(name)
        checked = check_value(doc_type, name, value)
        if value is None:
            out.fields[name] = FieldResult(None, 0.0, "none", "manual", reason="not_found")
            continue
        if not checked.ok:
            out.fields[name] = FieldResult(None, 0.0, "llm", "manual", {"match": "none"}, f"invalid_{checked.reason}")
            continue
        span = find_span(doc_type, name, checked.value, norm)
        conf = compute_confidence(span, True, None)
        if span.match == "none":  # unverified: not in the source text -> value dropped, manual entry
            out.fields[name] = FieldResult(None, 0.0, "llm", "manual", {"match": "none"}, "unverified")
            continue
        status = "suggested" if conf >= threshold else "manual"
        out.fields[name] = FieldResult(
            checked.value, conf, "llm", status,
            {"match": span.match, "offset": span.offset, "length": span.length},
            "" if status == "suggested" else "low_confidence",
        )
    return ""
