"""OpenRouter adapter: OpenAI-compatible chat completions over httpx. Fixed host; no user-supplied URLs."""

from __future__ import annotations

import time
from typing import Any

import httpx

from app.ai.prompts import SYSTEM_PROMPT, user_message
from app.ai.providers.base import ProviderError, ProviderResult, call_with_retries, parse_json_object

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterExtractor:
    name = "openrouter"

    def __init__(self, api_key: str, model: str, timeout: int = 30, max_output_tokens: int = 800,
                 client: httpx.Client | None = None) -> None:
        if not api_key or not model:
            raise ProviderError("NOT_CONFIGURED", "OPENROUTER_API_KEY and OPENROUTER_MODEL are both required.")
        self.model = model
        self._key = api_key
        self._max_out = max_output_tokens
        self._client = client or httpx.Client(timeout=timeout)

    def extract(self, doc_type: str, text: str, schema: dict[str, Any], prompt_version: str) -> ProviderResult:
        fields = list(schema.get("properties", {}))
        body = {
            "model": self.model, "temperature": 0, "max_tokens": self._max_out,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT + " Respond with JSON only."},
                {"role": "user", "content": user_message(doc_type, text, fields)},
            ],
            "response_format": {
                "type": "json_schema", "json_schema": {"name": "extraction", "strict": True, "schema": schema},
            },
        }
        started = time.monotonic()
        payload = call_with_retries(lambda: self._post(body))
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("MALFORMED_JSON", "unexpected response shape") from exc
        usage = payload.get("usage") or {}
        return ProviderResult(
            data=parse_json_object(content), provider=self.name, model=self.model,
            latency_ms=int((time.monotonic() - started) * 1000),
            tokens_in=usage.get("prompt_tokens"), tokens_out=usage.get("completion_tokens"),
        )

    def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            r = self._client.post(OPENROUTER_URL, json=body, headers={"Authorization": f"Bearer {self._key}"})
        except httpx.TimeoutException:
            raise ProviderError("TIMEOUT") from None
        except httpx.HTTPError:
            raise ProviderError("OUTAGE") from None
        if r.status_code == 429:
            raise ProviderError("RATE_LIMITED")
        if r.status_code in (401, 403):
            raise ProviderError("AUTH", "OPENROUTER_API_KEY was rejected.")
        if r.status_code in (400, 404):
            raise ProviderError("MODEL_REJECTED", "check OPENROUTER_MODEL")
        if r.status_code >= 500:
            raise ProviderError("OUTAGE")
        try:
            data = r.json()
        except ValueError:
            raise ProviderError("MALFORMED_JSON") from None
        if not isinstance(data, dict):
            raise ProviderError("MALFORMED_JSON")
        return data
