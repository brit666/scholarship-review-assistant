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
