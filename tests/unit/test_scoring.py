from decimal import Decimal

import pytest
from helpers import RUBRIC

from app.domain.scoring import ScoreError, disagreement, validate_rubric, validate_scores, weighted_total


def test_weighted_total():
    s = validate_scores(RUBRIC, {"academic": 10, "need": 5, "statement": 0})
    assert weighted_total(RUBRIC, s) == Decimal("6.0000")


@pytest.mark.parametrize("scores", [
    {"academic": 11, "need": 5, "statement": 5}, {"academic": -1, "need": 5, "statement": 5},
    {"academic": 5, "need": 5}, {"academic": 5, "need": 5, "statement": 5, "extra": 1},
    {"academic": True, "need": 5, "statement": 5}, {"academic": "x", "need": 5, "statement": 5},
    {"academic": None, "need": 5, "statement": 5},
])
def test_bad_scores_rejected(scores):
    with pytest.raises(ScoreError):
        validate_scores(RUBRIC, scores)


def test_disagreement_spread_and_flag():
    a = {"scores": {"academic": 9, "need": 9, "statement": 9}, "weighted_total": Decimal("9")}
    b = {"scores": {"academic": 4, "need": 5, "statement": 6}, "weighted_total": Decimal("4.8")}
    d = disagreement(RUBRIC, [a, b])
    assert d.spread == Decimal("4.2000") and d.flagged and d.per_criterion["academic"] == 5
    close = {"scores": {"academic": 8, "need": 9, "statement": 9}, "weighted_total": Decimal("8.6")}
    assert not disagreement(RUBRIC, [a, close]).flagged
    assert not disagreement(RUBRIC, [a]).flagged


def test_rubric_validation():
    validate_rubric(RUBRIC)
    with pytest.raises(ScoreError):
        validate_rubric({"criteria": [{"id": "a", "min": 5, "max": 1, "weight": 1}]})
    with pytest.raises(ScoreError):
        validate_rubric({"criteria": []})


def _rubric_with(extra: dict) -> dict:
    return {"criteria": [{"id": "a", "min": 0, "max": 10, "weight": 1, **extra}]}


def test_rubric_with_descriptions_and_bands_validates():
    validate_rubric(_rubric_with({
        "description": "Academic record",
        "bands": [
            {"from": 0, "to": 3, "text": "Weak"},
            {"from": 4, "to": 6, "text": "Average"},
            {"from": 7, "to": 10, "text": "Strong"},
        ],
    }))


def test_rubric_without_guide_still_validates():
    validate_rubric(_rubric_with({}))


@pytest.mark.parametrize("extra", [
    {"description": "x" * 201},
    {"bands": [{"from": 0, "to": 3, "text": "y" * 201}]},
    {"bands": [{"from": 0, "to": 3, "text": ""}]},
    {"bands": [{"from": 0, "to": 11, "text": "above the max"}]},
    {"bands": [{"from": -1, "to": 3, "text": "below the min"}]},
    {"bands": [{"from": 5, "to": 3, "text": "reversed"}]},
    {"bands": [{"from": "0", "to": 3, "text": "number sent as text"}]},
    {"bands": [{"from": 0, "to": 3}]},
    {"bands": [{"from": 0, "to": 3, "text": "t", "extra": 1}]},
    {"bands": [{"from": 0, "to": 1, "text": "t"}] * 11},
    {"bands": "not a list"},
])
def test_bad_guide_rejected(extra):
    with pytest.raises(ScoreError):
        validate_rubric(_rubric_with(extra))
