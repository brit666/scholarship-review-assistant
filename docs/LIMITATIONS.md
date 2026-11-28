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

## Phase 2 status (added)

- No document upload, OCR, extraction, LLM or suggester yet (Phase 3). `suggestions` is readable but nothing writes it.
- Database role passwords are not set (D-026); do not expose the compose network.
- The invalid-transition counter and login limiter state are in-process / per-database only; there is no metrics endpoint yet.
- Declaring a conflict after reviewers are assigned blocks that reviewer from scoring, but there is no un-assign/re-assign endpoint; the application then cannot reach `reviewed`.
- `deploy/backup.sh`, restore drill, retention purge and GHCR image workflow are Phase 4 (the `backup` compose service restarts until then).
- Reviewers see statement text as written; free text can contain identifying details that masking cannot detect.
- Rule sets, rubric, fairness criteria, conflict policy and appeals process are placeholders, not approved.
