# Threat model (Phase 1 draft)

Status: proposed blueprint implementation. Not validated. Kept current as phases land.

## Roles and permission matrix

`R` read, `W` write/create, `A` approve, `-` none. "own" = only records the user owns; "assigned" = only assigned, masked.

| Resource | Applicant | Reviewer | Committee | Admin | Public |
|---|---|---|---|---|---|
| Own account / login | RW own | RW own | RW own | RW own | - |
| Users and roles | - | - | - | RW | - |
| Conflict declarations | - | W (own) | R | RW | - |
| Scholarship (rules, budget, rubric) | R (open) | - | RW | R | - |
| Application | RW own (until submitted) | R assigned, masked | R | - | - |
| Documents | RW own | R assigned, masked metadata | R | - | - |
| Eligibility check | R own result | - | W (run) / R | - | - |
| Reviewer assignment | - | R own | W (run) / R | - | - |
| Review scores | - | RW own (signed) | R all, incl. disagreement | - | - |
| Award plan | - | - | RW / A (version-checked) | - | - |
| Decisions | R own | R own | RW | - | - |
| Appeals | RW own | - | R | - | - |
| AI suggestions (advisory) | - | - | R | R | - |
| Audit events | - | - | R | R | - |
| Public award list (allowlisted fields) | R | R | R | R | R |
| Approved exports | - | - | R | R | - |

The admin role manages users and conflicts only and has no decision powers.
Every access also checks tenant and object-level ownership (OWASP API1), not only role.

## Non-goals

- No model-only selection of winners; AI output is advisory and never changes state (I8).
- No claim that historical award patterns are fair ground truth.
- No claim of accuracy, fairness, production readiness, or legal validity of signatures.

## Blueprint threats

1. **Public award lists leaking fields.** Mitigation: dedicated public serializer with an allowlist; leakage test (I7).
2. **Need-based evidence privacy.** Mitigation: evidence encrypted at rest (AES-256-GCM), masked from reviewers, excluded from public lists and logs, audited reads.

## Abuse cases (CLAUDE.md section 15)

| Abuse case | Primary mitigation | Phase tested |
|---|---|---|
| Conflicted reviewer assigned/scoring | DB trigger + service check + API 403/409 (I1) | 2 |
| Budget overrun by concurrent approvals | Row lock + trigger + re-validation (I2) | 2 |
| Deleting rejected applications/appeal evidence | No hard deletes, FK RESTRICT (I3) | 2 |
| Editing approved records | Immutability triggers (I4) | 2 |
| Stale client overwrites newer decision | Version compare-and-swap, 409 (I5) | 2 |
| Cross-tenant read/write/job polling/file download | Composite FKs, RLS, 404 (I6) | 2 / 4 |
| Wrong-role calls | RBAC on every route | 2 / 4 |
| Token theft / reuse after logout | Hashed opaque tokens, expiry, revocation | 2 |
| Brute-forced login | Rate limit, backoff | 2 |
| Malicious uploads (wrong magic, bombs, oversize, malformed) | libmagic, limits, isolated parse worker | 3 |
| Prompt injection in documents | Fixed prompt, untrusted-data delimiting, no tools, span checks, flagging | 3 |
| PII sent to the AI provider | Redaction before every external call | 3 |
| AI provider outage / budget exhaustion | Manual route, workflow never blocked | 3 |
| Signature or payload tampering | Ed25519 verify over canonical payload | 2 / 4 |
| Worker crash / replayed job | Idempotency keys, at-least-once outbox, idempotent tasks | 2 / 4 |
| Reviewer sees identity fields | Masking incl. nested JSON and file metadata | 2 |
| Frontend XSS from API data | `textContent` only, strict CSP | 2 |
| Origin abuse | Exact-origin CORS allowlist, no wildcard | 2 |
| Lost keys / backups leaking keys | Separate key files; backup archive contains keys, documented | 4 |
| Concurrent duplicates (same idempotency key, double score, double approval, one job delivered twice) | Unique constraints, row locks, compare-and-swap; `tests/security/test_races.py` | 4 |
| Restore with wrong keys or altered rows | `scripts/verify_restore.py` re-verifies every signature; tested | 4 |
| Container compromise reaching the database | Only partly mitigated: no DB passwords between containers (D-026); parse worker has no internet | 4 (open) |
| Duplicate security headers behind the proxy | Caddy replaces them; live contract test | 4 |

Fixtures for these cases live in `tests/fixtures/` (section 14).
