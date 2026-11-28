# Decisions log

Choices made where CLAUDE.md is silent, plus open items the owner must resolve (section 19).

## Decisions

| ID | Decision | Reason |
|---|---|---|
| D-001 | Fixture generator uses the Python standard library only (hand-written minimal PDF and PNG writers). | No dependency needed to regenerate fixtures; output is byte-deterministic and checked against the committed files by a test. |
| D-002 | PDFs in fixtures contain ASCII text only (Helvetica). Mixed Bangla/English text lives in application `evidence.statement` and in `hostile_texts` / `redaction_samples`. | Embedding a Bangla font needs a font file and Pillow/reportlab. Rendered Bangla images/PDFs for OCR testing are deferred to Phase 3, where Tesseract is available. |
| D-003 | No JPEG fixture in Phase 1. | A valid JPEG cannot be written reliably without an imaging library. Added in Phase 3 with Pillow. |
| D-004 | The oversized-upload fixture is generated on demand (`generate.oversized_bytes(n)`), not committed. | Avoids a >5 MB file in git. |
| D-005 | Licence: MIT. | CLAUDE.md requires a LICENSE file but names none. Owner may change it. |
| D-006 | `pyproject.toml` declares runtime dependencies with lower bounds only. | A pinned lockfile needs the full stack installed and verified (Docker build), done in Phase 4. |
| D-007 | `docker-compose.yml` is a scaffold. It references entrypoints that do not exist yet: `app.init` (Phase 2), `app.jobs.celery_app` (Phase 2/3) and `deploy/backup.sh` (Phase 4). `docker compose config` validates; `up` will not fully work until those land. The GHCR image name uses `GHCR_OWNER` (default `owner`) and the GHCR build/push workflow is Phase 4. | Phase 1 forbids business logic; these are Phase 2+ deliverables. |
| D-008 | The test fixtures include a second tenant (`Other Synthetic Foundation`) alongside the required one. | Needed for the cross-tenant tests in section 15.2. |
| D-009 | Ruff line length 120 (not default 88); `E501` ignored in the fixture generator. | Fixture data reads better on one line. |
| D-010 | The app container image installs the `dev` extra (pytest, ruff, mypy). | Section 5 runs `pytest` and `ruff` through `docker compose run --rm api`. |
| D-011 | Dev compose disables `caddy` via a `disabled` profile. | Section 20.2: dev has no HTTPS. |
| D-012 | Fixtures carry no passwords. Tests set passwords themselves. | Avoids a credential-looking constant in the repo. |
| D-013 | The Postgres container uses `trust` auth on the internal compose network only (never published in production). `init` will set role passwords generated into the `secrets` volume. | Lets the stack start with no manual password step (section 20.1). To be revisited in Phase 2 when `init` exists. |

## Open items (owner must resolve; do not guess)

All use placeholders marked `PLACEHOLDER — NOT APPROVED`.

| Item | Current placeholder |
|---|---|
| Committee-approved eligibility rules | Fixture rule sets, `rule_version = PLACEHOLDER-NOT-APPROVED-v1` |
| Fairness criteria | None defined |
| Conflict policy | Reviewer/applicant conflicts declared manually; no automatic detection |
| Appeals process | Applicant may open one appeal on a rejected application; process owner undefined |
| Numeric AI/performance targets | Not set (`docs/EVALUATION.md` in Phase 3) |
| Retention periods | Not set |
| Hosting size | 2 vCPU / 4 GB RAM assumed |
| Gemini model name and free-tier limits | Check Google AI Studio at Phase 3 build time |
| Free-tier terms vs intended use | Unresolved; see README warning on paid tiers for sensitive data |
| Rubric criteria and weights | Fixture rubric `rubric-placeholder-1` |
