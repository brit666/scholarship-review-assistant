"""Rubric validation, weighted totals and reviewer disagreement (section 9.4). Pure, Decimal-based."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

_Q = Decimal("0.0001")


class ScoreError(ValueError):
    pass


def _dec(value: Any, what: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ScoreError(f"{what} must be a number")
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ScoreError(f"{what} must be a number") from None
    if not d.is_finite():
        raise ScoreError(f"{what} must be finite")
    return d


def validate_rubric(rubric: dict[str, Any]) -> None:
    criteria = rubric.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        raise ScoreError("rubric.criteria must be a non-empty list")
    seen: set[str] = set()
    for c in criteria:
        cid = c.get("id") if isinstance(c, dict) else None
        if not isinstance(cid, str) or not cid or cid in seen:
            raise ScoreError("each criterion needs a unique string id")
        seen.add(cid)
        lo, hi, w = _dec(c.get("min"), "min"), _dec(c.get("max"), "max"), _dec(c.get("weight"), "weight")
        if lo >= hi or w <= 0:
            raise ScoreError(f"criterion {cid}: need min < max and weight > 0")
    if "disagreement_threshold" in rubric and _dec(rubric["disagreement_threshold"], "disagreement_threshold") < 0:
        raise ScoreError("disagreement_threshold must be >= 0")


def validate_scores(rubric: dict[str, Any], scores: dict[str, Any]) -> dict[str, Decimal]:
    """Every criterion present, no extras, each within [min, max]. Raises ScoreError (-> 422)."""
    criteria = {c["id"]: c for c in rubric["criteria"]}
    if set(scores) != set(criteria):
        missing, extra = sorted(set(criteria) - set(scores)), sorted(set(scores) - set(criteria))
        raise ScoreError(f"scores must cover exactly the rubric criteria (missing={missing}, unknown={extra})")
    out: dict[str, Decimal] = {}
    for cid, c in criteria.items():
        v = _dec(scores[cid], cid)
        if not (_dec(c["min"], "min") <= v <= _dec(c["max"], "max")):
            raise ScoreError(f"score for {cid} is outside [{c['min']}, {c['max']}]")
        out[cid] = v
    return out


def weighted_total(rubric: dict[str, Any], scores: dict[str, Decimal]) -> Decimal:
    total_w = sum((_dec(c["weight"], "weight") for c in rubric["criteria"]), Decimal(0))
    acc = sum((scores[c["id"]] * _dec(c["weight"], "weight") for c in rubric["criteria"]), Decimal(0))
    return (acc / total_w).quantize(_Q)


@dataclass(frozen=True)
class Disagreement:
    spread: Decimal
    per_criterion: dict[str, Decimal]
    flagged: bool


def disagreement(rubric: dict[str, Any], reviews: list[dict[str, Any]]) -> Disagreement:
    """``reviews`` items: {"scores": {...}, "weighted_total": number}. Spread = max - min."""
    if len(reviews) < 2:
        return Disagreement(Decimal(0), {}, False)
    totals = [_dec(r["weighted_total"], "weighted_total") for r in reviews]
    spread = (max(totals) - min(totals)).quantize(_Q)
    per: dict[str, Decimal] = {}
    for c in rubric["criteria"]:
        vals = [_dec(r["scores"][c["id"]], c["id"]) for r in reviews]
        per[c["id"]] = max(vals) - min(vals)
    threshold = _dec(rubric.get("disagreement_threshold", 2), "disagreement_threshold")
    return Disagreement(spread, per, spread > threshold)
