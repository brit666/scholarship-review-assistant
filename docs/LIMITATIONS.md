# Limitations

This is a proposed blueprint implementation. It is not a validated product. It makes no claim of
accuracy, fairness, production readiness, or legal validity of signatures (signatures only show
integrity of a stored record).

## Current state (end of Phase 1)

- Only the scaffold exists: repo layout, config defaults, health endpoints, CI, compose files, docs, synthetic fixtures.
- No business logic: no schema, auth, eligibility, assignment, allocation, signing, jobs, AI, or screens.
- `docker-compose.yml` validates but cannot start the full stack yet (see `DECISIONS.md` D-007).
- The Docker image build and CI workflow have not been run in this phase.
- No lockfile; dependencies are lower-bounded only.

## Placeholders awaiting the owner

Eligibility rules, rubric, fairness criteria, conflict policy, appeals process, AI/performance targets,
retention periods, and hosting size are placeholders marked `PLACEHOLDER — NOT APPROVED`.

## Known fixture gaps

No JPEG fixture and no Bangla-rendered PDF/image yet (DECISIONS D-002, D-003).
