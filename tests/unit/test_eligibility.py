import json

import pytest

from app.domain.eligibility import RuleError, evaluate, validate_rules

RULES = {
    "rule_version": "v1",
    "rules": [
        {"id": "gpa", "type": "min", "field": "gpa", "value": 3.5, "message": "gpa"},
        {"id": "inc", "type": "max", "field": "income", "value": 1000, "message": "income"},
        {"id": "prog", "type": "equals", "field": "program", "value": "STEM", "message": "program"},
        {"id": "dist", "type": "in_set", "field": "district", "value": ["A", "B"], "message": "district"},
        {"id": "doc", "type": "required_document", "document": "transcript", "message": "doc"},
        {"id": "dl", "type": "date_before", "field": "on", "value": "2026-03-31", "message": "late"},
        {"id": "st", "type": "date_after", "field": "on", "value": "2026-01-01", "message": "early"},
    ],
}
GOOD = {"gpa": 3.5, "income": 1000, "program": "STEM", "district": "A", "documents": ["transcript"], "on": "2026-02-01"}


def test_all_pass():
    r = evaluate(GOOD, RULES)
    assert r.passed and r.reasons == [] and r.rule_version == "v1"


@pytest.mark.parametrize(
    "field,value,rule_id",
    [("gpa", 3.49, "gpa"), ("income", 1001, "inc"), ("program", "ARTS", "prog"), ("district", "Z", "dist"),
     ("documents", [], "doc"), ("on", "2026-03-31", "dl"), ("on", "2026-01-01", "st")],
)
def test_each_rule_type_fails_with_its_id(field, value, rule_id):
    r = evaluate({**GOOD, field: value}, RULES)
    assert not r.passed
    assert rule_id in [x.rule_id for x in r.reasons]


def test_missing_and_malformed_values_fail_not_crash():
    r = evaluate({}, RULES)
    assert not r.passed and len(r.reasons) == len(RULES["rules"])
    assert not evaluate({**GOOD, "gpa": "abc", "on": "not-a-date", "documents": "transcript"}, RULES).passed
    assert not evaluate({**GOOD, "gpa": True}, RULES).passed  # booleans are not numbers


def test_deterministic_same_input_same_result():
    results = {json.dumps(evaluate(GOOD, RULES).to_json(), sort_keys=True) for _ in range(20)}
    assert len(results) == 1


def test_fixture_rule_sets_validate(data):
    for s in data["scholarships"]:
        validate_rules(s["rules"])


@pytest.mark.parametrize("bad", [
    {}, {"rules": []}, {"rules": [{"id": "x", "type": "nope", "field": "f", "value": 1, "message": "m"}]},
    {"rules": [{"id": "x", "type": "min", "field": "f", "value": "abc", "message": "m"}]},
    {"rules": [{"id": "x", "type": "min", "field": "f", "value": 1}]},
    {"rules": [{"id": "x", "type": "min", "field": "f", "value": 1, "message": "m"}] * 2},
])
def test_malformed_rule_sets_are_rejected(bad):
    with pytest.raises(RuleError):
        validate_rules(bad)
