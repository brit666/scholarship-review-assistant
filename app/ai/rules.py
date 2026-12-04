"""Deterministic rule/template extraction, always preferred over the LLM when it succeeds (CLAUDE.md 11.2 step 2)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.ai.textnorm import normalize
from app.ai.validate import check_value

_SEP = r"\s*[:=\-]?\s*"
_ISO = r"(\d{4}-\d{2}-\d{2})"

_RULES: dict[str, dict[str, re.Pattern[str]]] = {
    "transcript": {
        "cgpa": re.compile(rf"(?i)\b(?:cgpa|gpa)\b{_SEP}(\d(?:\.\d{{1,2}})?)\b"),
        "credits": re.compile(rf"(?i)\bcredits?\b{_SEP}(\d{{1,3}})\b"),
    },
    "income_certificate": {
        "annual_income": re.compile(
            rf"(?i)(?:annual\s+(?:family\s+)?income|বার্ষিক আয়){_SEP}(?:BDT|Tk\.?|৳)?\s*(\d[\d,]*(?:\.\d+)?)"
        ),
        "issued_date": re.compile(rf"(?i)(?:issued|date of issue|তারিখ){_SEP}{_ISO}"),
    },
    "recommendation_letter": {
        "issued_date": re.compile(rf"(?i)(?:issued|date of issue|তারিখ){_SEP}{_ISO}"),
    },
    "national_id": {
        "id_number": re.compile(rf"(?i)(?:id\s*number|nid|জাতীয় পরিচয়পত্র নম্বর){_SEP}(\d[\d ]{{6,18}}\d)"),
        "date_of_birth": re.compile(rf"(?i)(?:date of birth|dob|জন্ম তারিখ){_SEP}{_ISO}"),
    },
}


@dataclass(frozen=True)
class RuleHit:
    value: Any
    offset: int  # offset into normalize(text)
    length: int


def extract_by_rules(doc_type: str, text: str) -> dict[str, RuleHit]:
    src = normalize(text)
    hits: dict[str, RuleHit] = {}
    for field, pattern in _RULES.get(doc_type, {}).items():
        m = pattern.search(src)
        if not m:
            continue
        raw = m.group(1)
        if field in ("annual_income",):
            raw_val: Any = float(raw.replace(",", ""))
            raw_val = int(raw_val) if raw_val.is_integer() else raw_val
        elif field in ("cgpa",):
            raw_val = float(raw)
        elif field == "credits":
            raw_val = int(raw)
        elif field == "id_number":
            raw_val = re.sub(r"\s+", "", raw)
        else:
            raw_val = raw
        checked = check_value(doc_type, field, raw_val)
        if checked.ok:  # a rule hit that fails validation is dropped, not trusted
            hits[field] = RuleHit(checked.value, m.start(1), len(raw))
    return hits
