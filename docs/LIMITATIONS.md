# Limitations

This is a proposed blueprint implementation. It is not a validated product. It makes no claim of
accuracy, fairness, production readiness, or legal validity of signatures (signatures only show
integrity of a stored record).

## Placeholders awaiting the owner

Eligibility rules, rubric, fairness criteria, conflict policy, appeals process, AI/performance targets,
retention periods, and hosting size are placeholders marked `PLACEHOLDER — NOT APPROVED`.

## Known fixture gaps

No JPEG fixture and no Bangla-rendered PDF/image yet (DECISIONS D-002, D-003).

## Phase 2 status (added)

- Document upload and extraction review are in the applicant and committee pages (`frontend/js/documents.js`). Extracted values are advisory until a person confirms them. Upload is open only while the application is `submitted`. The page does not poll: press Refresh to see parse and extraction progress.
- Database role passwords are not set (D-026); do not expose the compose network.
- The invalid-transition counter and login limiter state are in-process / per-database only; there is no metrics endpoint yet.
- Declaring a conflict after reviewers are assigned blocks that reviewer from scoring, but there is no un-assign/re-assign endpoint; the application then cannot reach `reviewed`.
- Reviewers see statement text as written; free text can contain identifying details that masking cannot detect.
- Rule sets, rubric, fairness criteria, conflict policy and appeals process are placeholders, not approved.

## Phase 3 status (added)

- No real Gemini or OpenRouter call has been made in this build: no API key was available. The adapters are tested against mocked SDK/HTTP clients and the fake provider. The default model name and the free-tier terms must be checked by the owner (D-028).
- OCR (Tesseract `ben+eng`) runs, but the only scan fixture is a synthetic image without readable text, so OCR accuracy on real Bangla or English scans is untested.
- Redaction is pattern-based and best effort (labelled names/addresses, emails, phones, 9+ digit numbers). Unlabelled names or addresses in free text can reach the provider. Use a paid API tier for sensitive data.
- The suggester is trained on synthetic templates; its held-out scores (see `docs/EVALUATION.md`) say nothing about real applicants. Override rate, completion time and invalid-transition metrics have no data yet.
- Parse isolation uses a child process with a timeout; the memory cap (RLIMIT_AS) applies on Linux only. No ClamAV hook is enabled (interface only).
- The confidence threshold (0.70) and all other numeric AI targets are unset placeholders for the owner.

## Phase 4 status (added)

Not done, or done only partly:

- **Fresh-machine test not done.** The stack was run end to end only on one Windows machine with Docker Desktop, with `API_DOMAIN=localhost` (Caddy's local certificate). No real hostname, no Let's Encrypt issuance, no reboot test and no GitHub Pages deployment were exercised. The Pages and GHCR workflows have never run on GitHub.
- **Numeric targets not accepted.** The owner has not set or accepted any AI or performance targets (`docs/EVALUATION.md`).
- **No retention policy or purge job.** Retention periods are unset and nothing deletes data on a schedule.
- **No cost/latency measurement and no telemetry.** There is no p95 latency, job-time or record-count reporting.
- **Database access:** the `app` and `owner` roles have no passwords and the database trusts connections on the compose network (D-013, D-026). Any container on that network reaches the database.
- **Key rotation is not implemented** (see RUNBOOK): no re-encryption tool, and verification does not select a key by `signer_key_id`. Backups contain the keys.
- **Restore drill** was run locally with little data; a drill with real data volumes on a real host has not been done. `deploy/*.sh` need a POSIX shell (Git Bash or WSL on Windows).
- **Backups stay on the same machine** unless the operator copies them away; nothing ships them off-host.
- **413 responses** produced by Caddy itself (oversized body) carry no security headers; they have no body.
- **No automated browser test in CI.** Playwright flows exist (`tests/e2e`) but are run by hand. `scripts/seed_sample.py` (optional sample data) does not exist yet.
- Dependencies are pinned in `requirements.lock`, taken from the image the tests passed on; there is no automated update or vulnerability scanning.
- The race tests drive concurrency through one in-process test client against real Postgres locks, not several API replicas.
