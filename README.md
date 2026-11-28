# Scholarship Application Review Assistant

A workflow tool for reviewing scholarship applications within a fixed budget:
submit, validate, mask identity fields, assign independent reviewers, compare scores, allocate, publish a minimal result.
Deterministic code makes every decision; AI output is advisory only.

**Status: Phase 1 scaffold only.** This is a proposed blueprint implementation, not a validated product.
It makes no claim of accuracy, fairness, or production readiness. See [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

> **Warning:** use a paid API tier for any sensitive data.

The full hosting guide (Phase 4) will replace this file. Build order and rules: [CLAUDE.md](CLAUDE.md).

## Developing

```
pip install -e ".[dev]"
python tests/fixtures/generate.py   # regenerate synthetic fixtures
pytest -q
```
