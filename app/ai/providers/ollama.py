"""Ollama adapter: optional, local development only. POST {OLLAMA_URL}/api/chat with the schema in `format`."""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.ai.prompts import SYSTEM_PROMPT, user_message
from app.ai.providers.base import ProviderError, ProviderResult, call_with_retries, parse_json_object


class OllamaExtractor:
    name = "ollama"

    def __init__(self, url: str, model: str, timeout: int = 30, client: httpx.Client | None = None) -> None:
        self._url = url.rstrip("/")
        self.model = model
        self._client = client or httpx.Client(timeout=timeout)

    def extract(self, doc_type: str, text: str, schema: dict[str, Any], prompt_version: str) -> ProviderResult:
        fields = list(schema.get("properties", {}))
        body = {
            "model": self.model, "stream": False, "format": schema, "options": {"temperature": 0},
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": user_message(doc_type, text, fields)}],
        }
        started = time.monotonic()

        def post() -> dict[str, Any]:
            try:
                r = self._client.post(f"{self._url}/api/chat", json=body)
            except httpx.TimeoutException:
                raise ProviderError("TIMEOUT") from None
            except httpx.HTTPError:
                raise ProviderError("OUTAGE") from None
            if r.status_code == 429:
                raise ProviderError("RATE_LIMITED")
            if r.status_code >= 500:
                raise ProviderError("OUTAGE")
            if r.status_code >= 400:
                raise ProviderError("MODEL_REJECTED", "check OLLAMA_MODEL")
            try:
                return dict(r.json())
            except (ValueError, TypeError):
                raise ProviderError("MALFORMED_JSON") from None

        payload = call_with_retries(post)
        content = (payload.get("message") or {}).get("content", "")
        return ProviderResult(
            data=parse_json_object(content), provider=self.name, model=self.model,
            latency_ms=int((time.monotonic() - started) * 1000),
            tokens_in=payload.get("prompt_eval_count"), tokens_out=payload.get("eval_count"),
        )
