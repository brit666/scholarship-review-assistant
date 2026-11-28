"""Eligibility: a pure function over versioned rule JSON (I9). Never uses AI output."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Final

RULE_TYPES: Final = frozenset({"min", "max", "equals", "in_set", "required_document", "date_before", "date_after"})


class RuleError(ValueError):
    """The rule set itself is malformed (a configuration error, not an applicant failure)."""


@dataclass(frozen=True)
class Reason:
    rule_id: str
    message: str


@dataclass(frozen=True)
class EligibilityResult:
    passed: bool
    reasons: list[Reason]
    rule_version: str

    def to_json(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "rule_version": self.rule_version,
            "reasons": [{"rule_id": r.rule_id, "message": r.message} for r in self.reasons],
        }


def _num(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def validate_rules(rules: dict[str, Any]) -> None:
    """Raise RuleError if the rule set is malformed. Called when a scholarship is created."""
    items = rules.get("rules")
    if not isinstance(items, list) or not items:
        raise RuleError("rules.rules must be a non-empty list")
    seen: set[str] = set()
    for rule in items:
        if not isinstance(rule, dict):
            raise RuleError("each rule must be an object")
        rid, rtype = rule.get("id"), rule.get("type")
        if not isinstance(rid, str) or not rid or rid in seen:
            raise RuleError("each rule needs a unique string id")
        seen.add(rid)
        if rtype not in RULE_TYPES:
            raise RuleError(f"rule {rid}: unsupported type {rtype!r}")
        if not isinstance(rule.get("message"), str) or not rule["message"]:
            raise RuleError(f"rule {rid}: a human-readable message is required")
        if rtype == "required_document":
            if not isinstance(rule.get("document"), str):
                raise RuleError(f"rule {rid}: 'document' is required")
            continue
        if not isinstance(rule.get("field"), str) or "value" not in rule:
            raise RuleError(f"rule {rid}: 'field' and 'value' are required")
        if rtype in ("min", "max") and _num(rule["value"]) is None:
            raise RuleError(f"rule {rid}: value must be a number")
        if rtype in ("date_before", "date_after") and _date(rule["value"]) is None:
            raise RuleError(f"rule {rid}: value must be an ISO date")
        if rtype == "in_set" and not isinstance(rule["value"], list):
            raise RuleError(f"rule {rid}: value must be a list")


def _passes(rule: dict[str, Any], fields: dict[str, Any]) -> bool:
    rtype = rule["type"]
    if rtype == "required_document":
        docs = fields.get("documents")
        return bool(isinstance(docs, list) and rule["document"] in docs)
    actual = fields.get(rule["field"])
    expected = rule["value"]
    if rtype in ("min", "max"):
        a, e = _num(actual), _num(expected)
        if a is None or e is None:
            return False
        return a >= e if rtype == "min" else a <= e
    if rtype == "equals":
        return bool(actual == expected)
    if rtype == "in_set":
        return bool(actual in expected)
    a_date, e_date = _date(actual), _date(expected)
    if a_date is None or e_date is None:
        return False
    return a_date < e_date if rtype == "date_before" else a_date > e_date


def evaluate(application_fields: dict[str, Any], rules: dict[str, Any]) -> EligibilityResult:
    """Same input + same rule_version always gives the same result. Missing/invalid values fail the rule."""
    failed = [
        Reason(rule_id=r["id"], message=r["message"])
        for r in rules.get("rules", [])
        if not _passes(r, application_fields)
    ]
    return EligibilityResult(passed=not failed, reasons=failed, rule_version=str(rules.get("rule_version", "")))
