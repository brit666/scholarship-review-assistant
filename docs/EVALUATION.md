# Evaluation (Phase 3)

Nothing here is evidence of real-world accuracy or fairness. Every number below comes from synthetic data.

## Owner-set targets (PLACEHOLDER — NOT APPROVED)

The owner must set these before any evaluation counts. Until then they are blank on purpose.

| Measure | Target | Status |
|---|---|---|
| Routing accuracy (category) | _owner fills in_ | unset |
| Critical-condition recall | _owner fills in_ | unset |
| Override rate (human changes a suggestion) | _owner fills in_ | no data |
| Completion time | _owner fills in_ | no data |
| Invalid-transition count | _owner fills in_ | counted in-process only |
| Extraction field accuracy (confirmed vs suggested) | _owner fills in_ | no data |

## Baseline vs candidate

| | Baseline (rules / manual entry) | Candidate (rules + LLM extraction + suggester) |
|---|---|---|
| Extraction | Regex templates; everything else manual | Same, plus LLM for missing fields, span-verified and confidence-gated |
| Routing | Committee sorts by hand | TF-IDF + LogisticRegression suggestion, advisory only |
| Decisions | Deterministic code + humans | Unchanged (I8, I9) |

### Extraction (synthetic fixtures, fake/mocked providers)

Covered by `tests/unit/test_ai_pipeline.py` and `tests/integration/test_documents_ai.py`: rules extract the transcript, income, ID and date fields without any external call; a model value not present in the source text is dropped as `unverified`; every provider failure (timeout, 429, outage, malformed JSON, schema violation, hallucinated value, exhausted daily budget) ends in the manual route; hostile text is flagged and changes no result. A real-provider benchmark was not run (no key).

### Suggester (synthetic data, `python scripts/train_suggester.py`)

480 synthetic rows (160 applicants x 3 cycles, 5% label noise). Splits: GroupKFold(5) by applicant, and leave-one-cycle-out. No applicant or cycle appears on both sides of a split.

| Split | Routing accuracy | Priority accuracy | Critical-condition recall |
|---|---|---|---|
| By applicant | 0.969 | 1.000 | 1.000 |
| By cycle | 0.969 | 1.000 | 1.000 |

The synthetic templates are easy to separate, so these scores are close to ceiling and mean little. They show the evaluation pipeline works, not that the model is good. The saved artifact's metadata (data hash, split, metrics) is written next to it as JSON.

Rerun the same suite on each approved model/policy revision (`pytest -q`).
