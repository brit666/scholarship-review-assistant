"""Provider interface (CLAUDE.md 11.4). Adapters return parsed JSON only; model output is data, never an instruction."""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

T = TypeVar("T")

RETRYABLE = {"RATE_LIMITED", "OUTAGE", "TIMEOUT"}


class ProviderError(Exception):
    """code: TIMEOUT | RATE_LIMITED | OUTAGE | MALFORMED_JSON | AUTH | MODEL_REJECTED | BUDGET_EXHAUSTED | NOT_CONFIGURED"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ProviderResult:
    data: dict[str, Any]
    provider: str
    model: str
    latency_ms: int
    tokens_in: int | None = None
    tokens_out: int | None = None


class Extractor(Protocol):
    name: str
    model: str

    def extract(self, doc_type: str, text: str, schema: dict[str, Any], prompt_version: str) -> ProviderResult: ...


def parse_json_object(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise ProviderError("MALFORMED_JSON") from exc
    if not isinstance(data, dict):
        raise ProviderError("MALFORMED_JSON", "not an object")
    return data


def call_with_retries[T](
    fn: Callable[[], T], attempts: int = 3, base_delay: float = 1.0, sleep: Callable[[float], None] = time.sleep
) -> T:
    """Max 3 attempts, exponential backoff with jitter, only on 429/5xx/timeout class errors."""
    for i in range(attempts):
        try:
            return fn()
        except ProviderError as exc:
            if exc.code not in RETRYABLE or i == attempts - 1:
                raise
            sleep(base_delay * (2**i) * (0.5 + random.random()))  # jitter, not security
    raise ProviderError("OUTAGE")  # unreachable
