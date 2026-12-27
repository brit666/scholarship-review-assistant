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
| D-007 | (Resolved in Phase 4, see D-036 to D-044.) `docker-compose.yml` was a scaffold. It references entrypoints that do not exist yet: `app.init` (Phase 2), `app.jobs.celery_app` (Phase 2/3) and `deploy/backup.sh` (Phase 4). `docker compose config` validates; `up` will not fully work until those land. The GHCR image name uses `GHCR_OWNER` (default `owner`) and the GHCR build/push workflow is Phase 4. | Phase 1 forbids business logic; these are Phase 2+ deliverables. |
| D-008 | The test fixtures include a second tenant (`Other Synthetic Foundation`) alongside the required one. | Needed for the cross-tenant tests in section 15.2. |
| D-009 | Ruff line length 120 (not default 88); `E501` ignored in the fixture generator. | Fixture data reads better on one line. |
| D-010 | The app container image installs the `dev` extra (pytest, ruff, mypy). | Section 5 runs `pytest` and `ruff` through `docker compose run --rm api`. |
| D-011 | Dev compose disables `caddy` via a `disabled` profile. | Section 20.2: dev has no HTTPS. |
| D-012 | Fixtures carry no passwords. Tests set passwords themselves. | Avoids a credential-looking constant in the repo. |
| D-013 | The Postgres container uses `trust` auth on the internal compose network only (never published in production). `init` will set role passwords generated into the `secrets` volume. | Lets the stack start with no manual password step (section 20.1). To be revisited in Phase 2 when `init` exists. |
| D-014 | Services use SQLAlchemy Core (`text()` with bound parameters) over the schema defined in the raw-SQL Alembic migration; `app/models` holds no ORM classes. | The schema (RLS, triggers, composite FKs) lives in SQL; ORM classes would duplicate it. Parameterised queries only, as required. |
| D-015 | `evidence`, `masked_view` and appeal evidence are stored AES-GCM encrypted (`*_enc bytea`) instead of plain `json` columns. | Section 12 requires encrypting evidence; masked_view carries need-based data so it is encrypted too. |
| D-016 | Ruff ignores E501 (long SQL strings) and B008 (FastAPI `Depends` defaults). | Standard FastAPI pattern; readability of SQL. |
| D-017 | One server-held Ed25519 key signs on behalf of reviewers and committee; the signer user id is inside the signed payload. | Per-user keys need a key-distribution design the file does not specify. Proves record integrity only. |
| D-018 | Added supporting endpoints not listed in 8.2: `GET /applications`, `GET /users`, `POST /users`, `GET /conflicts`, `GET /appeals`, `GET /award-plans/{id}`, `GET /scholarships/{id}/award-plans`, `POST /scholarships/{id}/scores-snapshots`, `POST /scholarships/{id}/publish`. Applicants may `GET /scholarships` (open ones, id/name/rule_version only). | Without them the screens in 17.5 cannot work: a snapshot id must come from somewhere, publishing needs an action, admins need user management. |
| D-019 | `submitted -> validated` in Phase 2 means: evidence declares a `documents` list. Required documents are checked by the eligibility rules, not by validation. Uploads and scan/parse status arrive in Phase 3. | Manual entry must work end to end now. |
| D-020 | `date_before` / `date_after` are strict (deadline day itself fails `date_before`). | Matches the names; owner may change. |
| D-021 | Plan approval signs one decision per application in the plan: funded ones `approve`, unfunded ones `reject` (reason records rank, score, outcome, remaining budget). Unfunded applications become `rejected` and may appeal. `ineligible` is terminal (no appeal path in the state table). | Uses the section 7 state machine unchanged. |
| D-022 | An upheld appeal creates an `appeal` plan + approved award sized `min(requested, cap)`; refused with 409 if the remaining budget is insufficient. | Keeps I2 and I10 for appeals. |
| D-023 | Phase 2 jobs run on Celery queue `jobs`, consumed by `worker-parse` (no internet). `worker-parse` is also attached to the `internal` network together with db/redis. | Phase 1 compose left db/redis unreachable from that worker. |
| D-024 | Login lockout: 5 failures lock the account 15 minutes (stored in `users`, works across workers). | Section 13 asks for lockout/backoff. |
| D-025 | `scholarships` are created `open`; `draft`/`closed` exist in the schema but have no transition endpoint. Status becomes `allocated` on plan approval. | No transition API specified. |
| D-026 | D-013 (trust auth between containers) is NOT resolved in Phase 2: the `app`/`owner` roles still have no passwords. Compromise of any app container therefore reaches the DB as the app role (and the owner role by URL). | Needs a db entrypoint that creates passwords before first start; deferred, tracked in LIMITATIONS. |
| D-027 | Browser tests live in `tests/e2e` (Playwright, npm tooling) and run against a fresh dev stack; they are not in CI yet. | Keeps `frontend/` npm-free. |
| D-028 | Default Gemini model `gemini-3.5-flash-lite`, checked against Google's model list on 2026-12-05 (listed stable; recommended there for new projects). Free-tier availability and limits were NOT confirmed from that page; the owner must check Google AI Studio. Override with `GEMINI_MODEL`. | CLAUDE.md 11.4 requires checking current docs at build time. |
| D-029 | Document types and extracted fields: transcript (`cgpa`, `credits`), income_certificate (`annual_income`, `issued_date`), recommendation_letter (`issued_date`), national_id (`id_number`, `date_of_birth`). `id_number` is rules-only/manual: identifiers are redacted before any LLM call, so the model cannot see them. | Section 11.2 names the types but not the fields. |
| D-030 | The LLM is asked only for fields the rules did not find, so "agreement with rule extraction" in the confidence formula is implemented but never contributes (no field has both). LLM confidence = span match (exact 0.90, normalized 0.80, fuzzy 0.50, none 0) x validity. Below `AI_CONFIDENCE_THRESHOLD` (0.70) a field goes to manual entry; fuzzy matches therefore always do. Rule hits get 0.95. | Follows 11.2 literally; the model's self-reported confidence is never used. |
| D-031 | Confirmed document fields feed eligibility only for evidence keys the applicant left empty (`cgpa`->`gpa`, `annual_income`->`family_income`); the applicant's manual entry is never overridden. Accepted uploads add their document type to `documents`. Confirmation (applicant or committee) may also enter a value by hand. | Section 9.1 requires human confirmation; precedence between manual and extracted values is unspecified. |
| D-032 | Upload validates size and libmagic type in the API; page/pixel limits and parsing run in a child process of `worker-parse` (timeout, RLIMIT_AS cap on Linux). A rejected file ends the parse job `succeeded` with the reason in `output_refs` and the document `rejected`. Files are AES-GCM encrypted in a private `objects` volume; parsed text is stored encrypted in `documents.text_enc`. | Keeps the rejection record instead of rolling it back. |
| D-033 | Suggestion job is queued on application submit and reads only the free-text `statement`. The artifact is trained on synthetic data at image build (`scripts/train_suggester.py`); no artifact = `manual_route`. | Section 11.3 does not say when suggestions are produced. |
| D-034 | Daily AI budget counter (`ai_usage`) and result cache (`ai_cache`) are per tenant in Postgres; the counter commits in its own transaction so a rolled-back job cannot refund a real call. | Redis would lose state; DB is the source of truth. |
| D-035 | Jobs route to Celery queues by kind through the outbox payload: `document_parse` -> `parse` (no internet), `document_extract` and `suggest` -> `ai`, others -> `jobs`. | Section 20.2 gives only `worker-ai` provider access. |
| D-036 | The `backup` service uses the stock `postgres:16` image (not the app image), so `pg_dump`/`pg_restore` always match the server. Archive = `db.dump` (custom format, no owners), `objects.tar`, `secrets/`, `MANIFEST`, as one `.tar.gz`. A one-off `restore` service (profile `tools`, never started by `up`) holds the only read-write mounts of the secrets and objects volumes. | The app image has no PostgreSQL 16 client; Debian's is 17 and cross-version restore can fail. |
| D-037 | `restore_inner.sh` creates the `app` role (same attributes as migration 0001) before `pg_restore`, and keeps privileges and RLS from the dump. | A brand-new cluster has no `app` role, and the dump's grants and policies reference it. |
| D-038 | `scripts/verify_restore.py` runs after every restore as the owner role: RLS forced, `app` role unprivileged, trigger functions present, approved awards within budget, all decision and review signatures verify, document files present. | Section 15.2 requires invariants and signatures to be re-verified after a restore. |
| D-039 | Dependencies are pinned in `requirements.lock` (a `pip freeze` of the image the suite passed on); the Dockerfile installs from it. `pyproject.toml` keeps lower bounds. | Section 20.2 asks for a lockfile; no resolver tool was added. |
| D-040 | Caddy sets its security headers with the deferred `>` prefix so they replace the API's instead of duplicating them (found by the live test: `X-Frame-Options: DENY, DENY`). It also removes the `Server` header. | Duplicate headers. |
| D-041 | Image name default is `ghcr.io/brit666/scholarship-review-assistant` (the repository owner); `GHCR_OWNER` can override it for a fork. `images.yml` pushes `latest` and the commit SHA on `main` only; pull requests build without pushing. `docker compose up --build` always builds locally. | Compose lists `image:` with a `build:` fallback (20.1 item 7). |
| D-042 | `frontend/` and `docs/` are no longer in `.dockerignore`. | Tests that read them failed inside the container, so `docker compose run --rm api pytest -q` was not green. They are small static files. |
| D-043 | Container tests are static contract tests over `docker-compose.yml`, the Dockerfile and the wrappers, plus a live check that runs only when `STACK_URL` is set. Backup/restore tests skip unless `pg_dump`/`pg_restore` match the server's major version; CI installs the matching client. | The suite must run both in a container and in CI without Docker-in-Docker. |
| D-044 | Scope of this change: hosting, wrappers, backup/restore, workflows, README, limitations, race and security tests. **Not done:** retention policy and purge job, telemetry and latency/cost measurement, fresh-machine test, owner acceptance of numeric targets. Recorded in LIMITATIONS. | Outside the task's scope; the Phase 4 gate is therefore not fully met. |
| D-045 | Document UI (`frontend/js/documents.js`, shared by applicant and committee pages): upload only while `submitted`; the confirm form is prefilled with each suggestion and sends only non-empty fields, so confirming unchanged suggestions is an explicit human action; no polling (Refresh button). `api.js` sends `FormData` without a JSON Content-Type. | Section 17.5 asks for job polling only for long-running actions; upload status is a list refresh. |
| D-046 | Reviewer scoring guide falls back to built-in EXAMPLE WORDING bands for `academic`, `need` and `statement` when a stored rubric has no bands. The fallback is in `frontend/js/reviewer.js` only; stored rubrics are not changed. | Scholarships created before bands existed show only name, weight and range otherwise. Example text is placeholder wording, not approved. |
| D-047 | Scoring guide bands and descriptions are display-only: validated in `validate_rubric` (max 200 characters of text, max 10 bands, `from <= to`, within min and max), never used in totals or signatures. | Explains the scale to reviewers without changing scoring. |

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
