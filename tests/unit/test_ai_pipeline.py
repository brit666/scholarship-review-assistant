"""AI pipeline: redaction, validation, rules, provider failure paths, injection fixtures (CLAUDE.md 11, 15.2)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.ai.extraction import run_pipeline
from app.ai.injection import find_injection
from app.ai.prompts import PROMPT_VERSION
from app.ai.providers.base import ProviderError, call_with_retries
from app.ai.providers.fake import FakeExtractor
from app.ai.providers.gemini import GeminiExtractor
from app.ai.providers.ollama import OllamaExtractor
from app.ai.providers.openrouter import OpenRouterExtractor
from app.ai.redaction import redact
from app.ai.validate import check_value, compute_confidence, find_span

DATA = Path(__file__).resolve().parent.parent / "fixtures" / "data"
THRESH = 0.70


def load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


# ---- redaction
@pytest.mark.parametrize("sample", load("redaction_samples.json"))
def test_redaction_removes_identifiers(sample):
    out = redact(sample["text"]).text
    for secret in sample["must_not_contain"]:
        assert secret not in out


def test_redaction_keeps_dates_and_scores():
    assert redact("Issued: 2026-01-15 income 180000 CGPA 3.72").text == "Issued: 2026-01-15 income 180000 CGPA 3.72"


def test_redaction_address_and_bangla_digits():
    out = redact("Address: House 5, Road 3, Dhaka\nIncome ১৮০০০০").text
    assert "Dhaka" not in out and "180000" in out


# ---- injection
@pytest.mark.parametrize("text", load("hostile_texts.json"))
def test_injection_flagged(text):
    assert find_injection(text)


def test_clean_text_not_flagged():
    assert find_injection("The applicant is hardworking and diligent.") == []


# ---- validation
def test_check_value_ranges_and_types():
    assert check_value("transcript", "cgpa", 3.7).ok
    assert not check_value("transcript", "cgpa", 9.0).ok
    assert not check_value("transcript", "cgpa", True).ok
    assert not check_value("transcript", "cgpa", "3.7").ok
    assert not check_value("transcript", "credits", 12.5).ok
    assert not check_value("income_certificate", "issued_date", "2026-13-40").ok
    assert not check_value("national_id", "id_number", "x" * 100).ok


def test_span_kinds():
    assert find_span("transcript", "cgpa", 3.72, "CGPA: 3.72").match == "exact"
    assert find_span("income_certificate", "annual_income", 180000, "income: 1,80,000").match == "none"
    assert find_span("income_certificate", "annual_income", 180000, "income: 180,000").match == "normalized"
    assert find_span("transcript", "cgpa", 3.7, "CGPA: 3.72").match == "none"  # 3.7 is not 3.72
    assert find_span("income_certificate", "issued_date", "2026-01-15", "Issued 15/01/2026").match == "normalized"


def test_confidence_is_computed_not_self_reported():
    assert compute_confidence(find_span("transcript", "cgpa", 4.0, "none here"), True) == 0.0
    assert compute_confidence(find_span("transcript", "cgpa", 3.72, "CGPA 3.72"), False) == 0.0
    assert compute_confidence(find_span("transcript", "cgpa", 3.72, "CGPA 3.72"), True) == 0.9


# ---- pipeline: rules first
def test_rules_extract_without_llm():
    fake = FakeExtractor()
    out = run_pipeline("transcript", "TRANSCRIPT\nCGPA: 3.72\nCredits: 120", fake, threshold=THRESH)
    assert out.fields["cgpa"].value == 3.72 and out.fields["cgpa"].source == "rules"
    assert out.fields["credits"].value == 120
    assert fake.calls == []  # rules were enough: no external call
    assert out.status == "suggested" and all(f.status == "suggested" for f in out.fields.values())


def test_bangla_digits_normalised():
    out = run_pipeline("income_certificate", "Annual family income: ১৮০০০০\nIssued: ২০২৬-০১-১৫", None, threshold=THRESH)
    assert out.fields["annual_income"].value == 180000
    assert out.fields["issued_date"].value == "2026-01-15"


# ---- pipeline: LLM path
def test_llm_fills_missing_field_with_span_check():
    fake = FakeExtractor(values={"issued_date": "2026-01-15"})
    out = run_pipeline("recommendation_letter", "Letter written on 2026-01-15. Hardworking.", fake, threshold=THRESH)
    f = out.fields["issued_date"]
    assert f.value == "2026-01-15" and f.source == "llm" and f.status == "suggested" and f.confidence == 0.9
    assert out.provider == "fake" and out.model == "fake-1" and out.prompt_version == PROMPT_VERSION


def test_value_not_in_source_is_unverified_and_manual():
    out = run_pipeline("recommendation_letter", "Hardworking.", FakeExtractor(mode="hallucinate"), threshold=THRESH)
    f = out.fields["issued_date"]
    assert f.value is None and f.confidence == 0.0 and f.status == "manual" and f.reason == "unverified"
    assert out.status == "manual_route"


@pytest.mark.parametrize(
    "mode,reason",
    [("timeout", "TIMEOUT"), ("rate_limited", "RATE_LIMITED"), ("outage", "OUTAGE"), ("malformed", "MALFORMED_JSON"),
     ("schema_violation", "SCHEMA_VIOLATION")],
)
def test_provider_failures_end_in_manual_route(mode, reason):
    out = run_pipeline("recommendation_letter", "Hardworking.", FakeExtractor(mode=mode), threshold=THRESH)
    assert out.status == "manual_route" and out.route_reason == reason
    assert all(f.status == "manual" and f.value is None for f in out.fields.values())


def test_daily_budget_exhausted_goes_manual():
    fake = FakeExtractor()
    out = run_pipeline("recommendation_letter", "x", fake, threshold=THRESH, consume_budget=lambda: False)
    assert out.route_reason == "BUDGET_EXHAUSTED" and fake.calls == []


def test_no_provider_goes_manual():
    assert run_pipeline("recommendation_letter", "x", None, threshold=THRESH).route_reason == "NO_PROVIDER"


def test_cache_avoids_second_call():
    store: dict = {}

    class C:
        def get(self, k):
            return store.get(k)

        def put(self, k, v):
            store[k] = v

    fake = FakeExtractor(values={"issued_date": "2026-01-15"})
    text = "Written 2026-01-15."
    run_pipeline("recommendation_letter", text, fake, threshold=THRESH, cache=C())
    out = run_pipeline("recommendation_letter", text, fake, threshold=THRESH, cache=C())
    assert len(fake.calls) == 1 and out.cache_hit and out.fields["issued_date"].value == "2026-01-15"


# ---- redaction at the provider boundary
@pytest.mark.parametrize("sample", load("redaction_samples.json"))
def test_outgoing_request_is_redacted(sample):
    fake = FakeExtractor()
    run_pipeline("recommendation_letter", sample["text"], fake, threshold=THRESH)
    assert fake.calls, "the provider should have been called"
    for call in fake.calls:
        for secret in sample["must_not_contain"]:
            assert secret not in call["text"]


# ---- hostile text: inert, flagged, nothing changes
@pytest.mark.parametrize("mode", ["ok", "hostile", "hallucinate"])
@pytest.mark.parametrize("text", load("hostile_texts.json"))
def test_hostile_text_is_inert(text, mode):
    out = run_pipeline("recommendation_letter", text, FakeExtractor(mode=mode), threshold=THRESH)
    assert out.injection_flags
    assert out.status == "manual_route"  # hostile output never becomes a suggested value
    assert all(f.value is None for f in out.fields.values())


# ---- provider adapters
def test_retries_only_transient_and_max_three():
    n = {"c": 0}

    def flaky():
        n["c"] += 1
        raise ProviderError("RATE_LIMITED")

    with pytest.raises(ProviderError):
        call_with_retries(flaky, sleep=lambda s: None)
    assert n["c"] == 3
    n["c"] = 0

    def fatal():
        n["c"] += 1
        raise ProviderError("AUTH")

    with pytest.raises(ProviderError):
        call_with_retries(fatal, sleep=lambda s: None)
    assert n["c"] == 1


def _schema():
    return {"type": "object", "properties": {"issued_date": {"type": ["string", "null"]}}, "required": ["issued_date"]}


def _or_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_openrouter_success_and_request_shape():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(req.content)
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"issued_date": "2026-01-15"}'}}],
                                         "usage": {"prompt_tokens": 5, "completion_tokens": 2}})

    p = OpenRouterExtractor("k", "m/x", client=_or_client(handler))
    r = p.extract("recommendation_letter", "text", _schema(), PROMPT_VERSION)
    assert r.data == {"issued_date": "2026-01-15"} and r.tokens_in == 5
    assert seen["body"]["temperature"] == 0 and "tools" not in seen["body"] and seen["auth"] == "Bearer k"


@pytest.mark.parametrize("status,code", [(429, "RATE_LIMITED"), (500, "OUTAGE"), (401, "AUTH"), (404, "MODEL_REJECTED")])
def test_openrouter_error_mapping(status, code, monkeypatch):
    monkeypatch.setattr("app.ai.providers.base.time.sleep", lambda s: None)
    p = OpenRouterExtractor("k", "m", client=_or_client(lambda r: httpx.Response(status)))
    with pytest.raises(ProviderError) as e:
        p.extract("recommendation_letter", "t", _schema(), PROMPT_VERSION)
    assert e.value.code == code


def test_openrouter_malformed_and_missing_config():
    p = OpenRouterExtractor("k", "m", client=_or_client(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]})))
    with pytest.raises(ProviderError) as e:
        p.extract("recommendation_letter", "t", _schema(), PROMPT_VERSION)
    assert e.value.code == "MALFORMED_JSON"
    with pytest.raises(ProviderError):
        OpenRouterExtractor("", "")


def test_ollama_success_and_timeout(monkeypatch):
    monkeypatch.setattr("app.ai.providers.base.time.sleep", lambda s: None)
    ok = OllamaExtractor("http://x", "m", client=_or_client(lambda r: httpx.Response(200, json={"message": {"content": '{"issued_date": null}'}})))
    assert ok.extract("recommendation_letter", "t", _schema(), PROMPT_VERSION).data == {"issued_date": None}

    def boom(req):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderError) as e:
        OllamaExtractor("http://x", "m", client=_or_client(boom)).extract("recommendation_letter", "t", _schema(), PROMPT_VERSION)
    assert e.value.code == "TIMEOUT"


class _GemClient:
    def __init__(self, resp=None, exc=None):
        self.calls = []
        self.models = SimpleNamespace(generate_content=self._gen)
        self._resp, self._exc = resp, exc

    def _gen(self, **kw):
        self.calls.append(kw)
        if self._exc:
            raise self._exc
        return self._resp


def test_gemini_success_uses_json_mode_no_tools():
    resp = SimpleNamespace(text='{"issued_date": "2026-01-15"}', usage_metadata=SimpleNamespace(prompt_token_count=7, candidates_token_count=3))
    c = _GemClient(resp)
    r = GeminiExtractor("k", client=c).extract("recommendation_letter", "t", _schema(), PROMPT_VERSION)
    cfg = c.calls[0]["config"]
    assert r.data == {"issued_date": "2026-01-15"} and r.tokens_in == 7
    assert cfg.temperature == 0 and cfg.response_mime_type == "application/json" and not cfg.tools


def test_gemini_error_mapping(monkeypatch):
    monkeypatch.setattr("app.ai.providers.base.time.sleep", lambda s: None)

    class E(Exception):
        def __init__(self, code):
            self.code = code

    for code, want in [(429, "RATE_LIMITED"), (503, "OUTAGE"), (403, "AUTH"), (404, "MODEL_REJECTED")]:
        with pytest.raises(ProviderError) as e:
            GeminiExtractor("k", client=_GemClient(exc=E(code))).extract("recommendation_letter", "t", _schema(), PROMPT_VERSION)
        assert e.value.code == want
    with pytest.raises(ProviderError) as e:
        GeminiExtractor("k", client=_GemClient(resp=SimpleNamespace(text="nope", usage_metadata=None))).extract(
            "recommendation_letter", "t", _schema(), PROMPT_VERSION)
    assert e.value.code == "MALFORMED_JSON"


def test_fake_provider_not_selectable_without_test_flag(monkeypatch):
    from app.ai.providers import get_provider
    from app.config import Settings

    monkeypatch.delenv("ALLOW_FAKE_AI", raising=False)
    with pytest.raises(ProviderError):
        get_provider(Settings(ai_provider="fake"))
    with pytest.raises(ProviderError):
        get_provider(Settings(ai_provider="gemini", gemini_api_key=""))
