"""Advisory suggestion classifier: TF-IDF + LogisticRegression for `category` and `priority` (CLAUDE.md 11.3).

Output is stored in `suggestions` and shown in an "Advisory" box. It is never an input to eligibility, assignment,
scoring or allocation (I8). Trained only on synthetic or consented data. No real-world accuracy is claimed.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, recall_score
from sklearn.model_selection import GroupKFold, LeaveOneGroupOut
from sklearn.pipeline import Pipeline

from app.ai.textnorm import normalize

SUGGESTER_VERSION = "tfidf-lr-v1"
CRITICAL = "critical"


@dataclass(frozen=True)
class Suggestion:
    category: str
    priority: str
    confidence: float
    status: str  # suggested | manual_route
    model_version: str


def _pipe() -> Pipeline:
    return Pipeline([
        ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True, min_df=2)),
        ("lr", LogisticRegression(max_iter=1000, C=4.0, random_state=0)),
    ])


def train(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """rows: text, category, priority. Returns the in-memory artifact (two fitted pipelines)."""
    texts = [normalize(r["text"]) for r in rows]
    cat, pri = _pipe(), _pipe()
    cat.fit(texts, [r["category"] for r in rows])
    pri.fit(texts, [r["priority"] for r in rows])
    return {"category": cat, "priority": pri, "version": SUGGESTER_VERSION}


def evaluate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Held-out evaluation: GroupKFold by applicant, and leave-one-programme-cycle-out. No applicant or cycle is ever
    in both the train and test side of a split. Numbers describe synthetic data only."""
    texts = np.array([normalize(r["text"]) for r in rows], dtype=object)
    out: dict[str, Any] = {}
    for name, groups, splitter in (
        ("by_applicant", [r["applicant"] for r in rows], GroupKFold(n_splits=5)),
        ("by_cycle", [r["cycle"] for r in rows], LeaveOneGroupOut()),
    ):
        pred_c: list[str] = [""] * len(rows)
        pred_p: list[str] = [""] * len(rows)
        for tr, te in splitter.split(texts, groups=groups):
            for target, store in (("category", pred_c), ("priority", pred_p)):
                m = _pipe().fit(texts[tr], [rows[i][target] for i in tr])
                for i, p in zip(te, m.predict(texts[te]), strict=True):
                    store[i] = p
        true_c, true_p = [r["category"] for r in rows], [r["priority"] for r in rows]
        out[name] = {
            "routing_accuracy": round(float(accuracy_score(true_c, pred_c)), 4),
            "priority_accuracy": round(float(accuracy_score(true_p, pred_p)), 4),
            "critical_condition_recall": round(float(recall_score(
                [p == CRITICAL for p in true_p], [p == CRITICAL for p in pred_p], zero_division=0)), 4),
            "n": len(rows),
        }
    return out


def data_hash(rows: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def save(artifact: dict[str, Any], directory: Path, metadata: dict[str, Any]) -> Path:
    import joblib

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"suggester-{artifact['version']}.joblib"
    joblib.dump(artifact, path)
    (directory / f"suggester-{artifact['version']}.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8")
    return path


def load(path: str | Path) -> dict[str, Any] | None:
    """Load a trusted artifact (our own file; joblib is pickle-based, so never load an untrusted path)."""
    import joblib

    p = Path(path)
    return joblib.load(p) if p.is_file() else None  # type: ignore[no-any-return]


def suggest(artifact: dict[str, Any] | None, text: str, threshold: float) -> Suggestion:
    """Any failure or low confidence yields `manual_route`; the manual route must always be usable."""
    if artifact is None:
        return Suggestion("", "", 0.0, "manual_route", "none")
    try:
        t = [normalize(text)]
        cp = artifact["category"].predict_proba(t)[0]
        pp = artifact["priority"].predict_proba(t)[0]
        category = str(artifact["category"].classes_[int(cp.argmax())])
        priority = str(artifact["priority"].classes_[int(pp.argmax())])
        conf = round(float(min(cp.max(), pp.max())), 4)
    except Exception:
        return Suggestion("", "", 0.0, "manual_route", artifact.get("version", "none"))
    status = "suggested" if conf >= threshold else "manual_route"
    return Suggestion(category, priority, conf, status, artifact["version"])
