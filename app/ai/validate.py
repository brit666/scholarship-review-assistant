"""Strict output validation and source-span verification (CLAUDE.md 11.5). Pure functions, no I/O."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from typing import Any

from app.ai.prompts import FIELD_SPECS
from app.ai.textnorm import normalize, squash

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_COMMA_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3})")


class SchemaViolation(Exception):
    """The provider output as a whole does not match the schema (extra keys, wrong shape). Whole result is discarded."""


@dataclass(frozen=True)
class Checked:
    ok: bool
    value: Any = None
    reason: str = ""


@dataclass(frozen=True)
class Span:
    match: str  # exact | normalized | fuzzy | none
    offset: int = -1  # offset into normalize(source_text)
    length: int = 0


def check_shape(raw: Any, requested: list[str]) -> dict[str, Any]:
    """Reject non-objects and ANY key that was not requested (no extra fields)."""
    if not isinstance(raw, dict):
        raise SchemaViolation("not an object")
    extra = set(raw) - set(requested)
    if extra:
        raise SchemaViolation("unexpected fields")
    return raw


def check_value(doc_type: str, field: str, value: Any) -> Checked:
    """Type, range and length validation. None means 'not found' and is not an error."""
    spec = FIELD_SPECS[doc_type][field]
    if value is None:
        return Checked(False, None, "not_found")
    kind = spec["type"]
    if kind in ("number", "integer"):
        if isinstance(value, bool) or not isinstance(value, int | float):
            return Checked(False, None, "type")
        if kind == "integer" and (isinstance(value, float) and not value.is_integer()):
            return Checked(False, None, "type")
        v: Any = int(value) if kind == "integer" else float(value)
        if v != v or v in (float("inf"), float("-inf")):  # NaN / inf
            return Checked(False, None, "range")
        if not (spec.get("min", float("-inf")) <= v <= spec.get("max", float("inf"))):
            return Checked(False, None, "range")
        return Checked(True, v)
    if not isinstance(value, str):
        return Checked(False, None, "type")
    if kind == "date":
        try:
            return Checked(True, date.fromisoformat(value).isoformat())
        except ValueError:
            return Checked(False, None, "type")
    if len(value) > spec.get("max_len", 64) or _CTRL.search(value) or not value.strip():
        return Checked(False, None, "length")
    return Checked(True, value.strip())


def _num_forms(v: float | int) -> list[str]:
    if isinstance(v, int) or float(v).is_integer():
        return [str(int(v))]
    s = repr(float(v))
    return [s, s.rstrip("0")]


def _find_bounded(hay: str, needle: str) -> int:
    start = 0
    while (i := hay.find(needle, start)) != -1:
        before = hay[i - 1] if i else " "
        after = hay[i + len(needle)] if i + len(needle) < len(hay) else " "
        if not (before.isdigit() or before == ".") and not (after.isdigit() or (after == "." and False)):
            return i
        start = i + 1
    return -1


def _date_forms(iso: str) -> list[str]:
    y, m, d = iso.split("-")
    return [f"{d}/{m}/{y}", f"{d}-{m}-{y}", f"{d}.{m}.{y}"]


def find_span(doc_type: str, field: str, value: Any, source_text: str) -> Span:
    """Locate the value in the source after normalisation. `none` means the value is not in the document."""
    src = normalize(source_text)
    kind = FIELD_SPECS[doc_type][field]["type"]
    if kind in ("number", "integer"):
        stripped = _COMMA_THOUSANDS.sub("", src)
        for form in _num_forms(value):
            if (i := _find_bounded(src, form)) != -1:
                return Span("exact", i, len(form))
            if (i := _find_bounded(stripped, form)) != -1:
                return Span("normalized", i, len(form))
        return Span("none")
    if kind == "date":
        if (i := src.find(value)) != -1:
            return Span("exact", i, len(value))
        for form in _date_forms(value):
            if (i := src.find(form)) != -1:
                return Span("normalized", i, len(form))
        return Span("none")
    if (i := src.find(value)) != -1:
        return Span("exact", i, len(value))
    low_src, low_val = squash(source_text), squash(value)
    if low_val and low_val in low_src:
        return Span("normalized", low_src.find(low_val), len(low_val))
    compact_src, compact_val = re.sub(r"[\s\-]", "", low_src), re.sub(r"[\s\-]", "", low_val)
    if compact_val and compact_val in compact_src:
        return Span("normalized", -1, len(compact_val))
    if len(low_val) >= 4:
        m = SequenceMatcher(None, low_src, low_val, autojunk=False).find_longest_match(0, len(low_src), 0, len(low_val))
        if m.size / len(low_val) >= 0.85:
            return Span("fuzzy", m.a, m.size)
    return Span("none")


_BASE = {"exact": 0.90, "normalized": 0.80, "fuzzy": 0.50, "none": 0.0}


def compute_confidence(span: Span, valid: bool, agrees_with_rules: bool | None = None) -> float:
    """Pipeline-computed, never the model's self-report: span match x validity x agreement with rule extraction."""
    if not valid or span.match == "none":
        return 0.0
    c = _BASE[span.match]
    if agrees_with_rules is True:
        c = min(1.0, c + 0.10)
    elif agrees_with_rules is False:
        c *= 0.5
    return round(c, 4)
