"""Gemini adapter via the google-genai SDK: JSON response mode, response schema, temperature 0 (CLAUDE.md 11.4)."""

from __future__ import annotations

import logging
import time
from typing import Any

from app.ai.prompts import SYSTEM_PROMPT, user_message
from app.ai.providers.base import ProviderError, ProviderResult, call_with_retries, parse_json_object

log = logging.getLogger(__name__)

# Checked against Google's model list on 2026-12-05 (docs/DECISIONS.md D-028). Override with GEMINI_MODEL.
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


class GeminiExtractor:
    name = "gemini"

    def __init__(self, api_key: str, model: str = "", timeout: int = 30, max_output_tokens: int = 800,
                 client: Any = None) -> None:
        self.model = model or DEFAULT_GEMINI_MODEL
        self._timeout = timeout
        self._max_out = max_output_tokens
        if client is None:
            from google import genai

            client = genai.Client(api_key=api_key, http_options={"timeout": timeout * 1000})
        self._client = client

    def extract(self, doc_type: str, text: str, schema: dict[str, Any], prompt_version: str) -> ProviderResult:
        fields = list(schema.get("properties", {}))
        started = time.monotonic()
        resp = call_with_retries(lambda: self._call(doc_type, text, schema, fields))
        usage = getattr(resp, "usage_metadata", None)
        return ProviderResult(
            data=parse_json_object(getattr(resp, "text", None) or ""),
            provider=self.name, model=self.model, latency_ms=int((time.monotonic() - started) * 1000),
            tokens_in=getattr(usage, "prompt_token_count", None),
            tokens_out=getattr(usage, "candidates_token_count", None),
        )

    def _call(self, doc_type: str, text: str, schema: dict[str, Any], fields: list[str]) -> Any:
        from google.genai import types

        try:
            return self._client.models.generate_content(
                model=self.model,
                contents=user_message(doc_type, text, fields),
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT, temperature=0, max_output_tokens=self._max_out,
                    response_mime_type="application/json", response_json_schema=schema,
                ),
            )
        except Exception as exc:  # map SDK errors to our codes; never log request/response bodies
            raise self._map(exc) from None

    def _map(self, exc: Exception) -> ProviderError:
        code = getattr(exc, "code", None)
        if isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
            return ProviderError("TIMEOUT")
        if code == 429:
            return ProviderError("RATE_LIMITED")
        if code in (401, 403):
            return ProviderError("AUTH", "GEMINI_API_KEY was rejected.")
        if code == 404 or (code == 400 and "model" in str(exc).lower()):
            log.error("Gemini rejected the model name. Check GEMINI_MODEL (currently %r).", self.model)
            return ProviderError("MODEL_REJECTED", f"check GEMINI_MODEL ({self.model})")
        if isinstance(code, int) and code >= 500:
            return ProviderError("OUTAGE")
        return ProviderError("OUTAGE", type(exc).__name__)
