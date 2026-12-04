"""Train and evaluate the advisory suggester on SYNTHETIC data only, then save a versioned artifact + metadata.

    python scripts/train_suggester.py [--out var/models]

The numbers it prints describe synthetic templates, not real applicants (docs/EVALUATION.md).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ai import suggester  # noqa: E402

CATEGORIES = {
    "financial_need": [
        "My family income is very low and we cannot pay tuition fees.",
        "Our household earns little; this scholarship is essential for my studies.",
        "আমার পরিবারের আয় খুবই কম, পড়ার খরচ চালানো কঠিন।",
    ],
    "academic_merit": [
        "I ranked first in my class and won the national mathematics olympiad.",
        "My grades are consistently top of the department and I published a paper.",
        "আমি ক্লাসে প্রথম হয়েছি এবং জাতীয় অলিম্পিয়াডে পুরস্কার পেয়েছি।",
    ],
    "special_circumstances": [
        "I have a long-term illness and missed a semester for treatment.",
        "I am the first in my family to attend university and care for my siblings.",
        "আমার দীর্ঘমেয়াদি অসুস্থতার কারণে একটি সেমিস্টার বাদ গেছে।",
    ],
    "general": [
        "I would like to continue my education and contribute to my community.",
        "I am interested in engineering and apply for this scholarship.",
        "আমি পড়াশোনা চালিয়ে যেতে চাই এবং সমাজের জন্য কাজ করতে চাই।",
    ],
}
PRIORITY_CUES = {
    "critical": ["I may have to drop out next month.", "We have no income at all right now.", "আমাকে আগামী মাসে পড়া ছাড়তে হতে পারে।"],
    "high": ["Fees are due soon.", "Support is needed this term.", "এই সেমিস্টারে সহায়তা প্রয়োজন।"],
    "normal": ["", "Thank you for considering my application.", "আপনাদের বিবেচনার জন্য ধন্যবাদ।"],
}
FILLER = ["My program is", "I study", "I live in a rural district.", "I am applying for the first time.", "ধন্যবাদ।"]


def synthetic_rows(seed: int = 7, n_applicants: int = 160, cycles: int = 3, label_noise: float = 0.05) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for a in range(n_applicants):
        for c in range(cycles):
            cat = rng.choice(list(CATEGORIES))
            pri = rng.choices(list(PRIORITY_CUES), weights=[1, 3, 6])[0]
            text = " ".join([rng.choice(CATEGORIES[cat]), rng.choice(PRIORITY_CUES[pri]), rng.choice(FILLER)]).strip()
            label_cat, label_pri = cat, pri
            if rng.random() < label_noise:  # imperfect labels, as real ones would be
                label_cat = rng.choice(list(CATEGORIES))
            rows.append({"text": text, "category": label_cat, "priority": label_pri,
                         "applicant": f"synthetic-{a}", "cycle": f"cycle-{c}"})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="var/models")
    args = ap.parse_args()
    rows = synthetic_rows()
    metrics = suggester.evaluate(rows)
    path = suggester.save(suggester.train(rows), Path(args.out), {
        "model_version": suggester.SUGGESTER_VERSION, "data": "synthetic", "data_hash": suggester.data_hash(rows),
        "rows": len(rows), "split": "GroupKFold(5) by applicant; leave-one-cycle-out", "metrics": metrics,
        "note": "Synthetic templates. Not evidence of real-world accuracy.",
    })
    print(json.dumps(metrics, indent=2))
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
