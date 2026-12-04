"""Suggester: advisory output, confidence gating, manual route fallback, group-held-out evaluation."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from train_suggester import synthetic_rows  # noqa: E402

from app.ai import suggester  # noqa: E402

ROWS = synthetic_rows(n_applicants=60)


def test_missing_model_or_failure_is_manual_route():
    s = suggester.suggest(None, "anything", 0.7)
    assert s.status == "manual_route"
    assert suggester.suggest({"category": object(), "priority": object(), "version": "x"}, "t", 0.7).status == "manual_route"


def test_confident_prediction_and_threshold_gating():
    art = suggester.train(ROWS)
    text = "My family income is very low and we cannot pay tuition fees. I may have to drop out next month."
    hi = suggester.suggest(art, text, 0.0)
    assert hi.category and hi.priority and hi.model_version == suggester.SUGGESTER_VERSION
    assert suggester.suggest(art, text, 1.01).status == "manual_route"  # below threshold never becomes a suggestion


def test_evaluation_is_group_held_out_and_reports_required_metrics():
    m = suggester.evaluate(ROWS)
    for split in ("by_applicant", "by_cycle"):
        assert {"routing_accuracy", "critical_condition_recall", "priority_accuracy", "n"} <= set(m[split])


def test_save_and_load_roundtrip(tmp_path):
    art = suggester.train(ROWS)
    path = suggester.save(art, tmp_path, {"data_hash": suggester.data_hash(ROWS)})
    assert suggester.load(path)["version"] == suggester.SUGGESTER_VERSION
    assert suggester.load(tmp_path / "missing.joblib") is None
