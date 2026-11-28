"""Masking: what a reviewer is allowed to see (section 9.2). Removes configured keys at any depth."""

from __future__ import annotations

from typing import Any, Final

# Always masked, whatever the scholarship configures. Identity fields are never needed to score.
BASELINE_MASK: Final = frozenset(
    {"name", "photo", "phone", "email", "national_id", "address", "contact", "applicant_ref", "applicant_user_id"}
)

# Uploaded-document metadata a reviewer may see (allowlist: file names and uploader details are identity leaks).
DOCUMENT_METADATA_ALLOWLIST: Final = frozenset({"type", "page_count", "status"})


def _norm(key: str) -> str:
    return key.strip().lower()


def mask(value: Any, mask_fields: list[str]) -> Any:
    """Return a deep copy of ``value`` without any dict key listed in ``mask_fields`` (or the baseline)."""
    blocked = BASELINE_MASK | {_norm(f) for f in mask_fields}
    return _mask(value, blocked)


def _mask(value: Any, blocked: frozenset[str] | set[str]) -> Any:
    if isinstance(value, dict):
        return {k: _mask(v, blocked) for k, v in value.items() if _norm(str(k)) not in blocked}
    if isinstance(value, list):
        return [_mask(v, blocked) for v in value]
    return value


def mask_document_metadata(meta: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in meta.items() if k in DOCUMENT_METADATA_ALLOWLIST}
