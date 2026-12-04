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

## Phase 3 status (added)

- No real Gemini or OpenRouter call has been made in this build: no API key was available. The adapters are tested against mocked SDK/HTTP clients and the fake provider. The default model name and the free-tier terms must be checked by the owner (D-028).
- OCR (Tesseract `ben+eng`) runs, but the only scan fixture is a synthetic image without readable text, so OCR accuracy on real Bangla or English scans is untested.
- Redaction is pattern-based and best effort (labelled names/addresses, emails, phones, 9+ digit numbers). Unlabelled names or addresses in free text can reach the provider. Use a paid API tier for sensitive data.
- The suggester is trained on synthetic templates; its held-out scores (see `docs/EVALUATION.md`) say nothing about real applicants. Override rate, completion time and invalid-transition metrics have no data yet.
- Parse isolation uses a child process with a timeout; the memory cap (RLIMIT_AS) applies on Linux only. No ClamAV hook is enabled (interface only).
- The confidence threshold (0.70) and all other numeric AI targets are unset placeholders for the owner.
