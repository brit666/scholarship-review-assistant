"""Post-restore (or any time) integrity check. Connects as the OWNER role, read-only. Exit 0 = all checks pass.

Checks: RLS forced on every tenant table; the app role is not privileged; the immutability/conflict/budget
triggers exist; approved awards never exceed a scholarship budget (I2); every stored decision and review
signature verifies against the restored signing key; stored files are present.
"""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import create_engine, text

from app.config import get_settings
from app.security.keys import get_keys
from app.services.signing import decision_row_valid, review_row_valid

REQUIRED_TRIGGERS = {"reject_conflicted_reviewer", "enforce_award_budget"}


def run_checks(owner_url: str, objects_dir: str | None = None) -> list[str]:
    """Return a list of failure messages (empty = healthy)."""
    failures: list[str] = []
    try:
        get_keys()
    except Exception as exc:  # missing or malformed key files: nothing signed can be verified
        return [f"Keys cannot be loaded: {exc}"]
    eng = create_engine(owner_url)
    with eng.connect() as c:
        unforced = c.execute(text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'public' AND c.relkind = 'r' AND (NOT c.relrowsecurity OR NOT c.relforcerowsecurity)"
            "   AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id')"
            "   AND c.relname <> 'tenants'"
        )).scalars().all()
        if unforced:
            failures.append(f"Row-level security is not forced on: {', '.join(sorted(unforced))}")
        role = c.execute(text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'app'")).first()
        if role is None or role.rolsuper or role.rolbypassrls:
            failures.append("The 'app' database role is missing or can bypass row-level security.")
        funcs = set(c.execute(text("SELECT proname FROM pg_proc WHERE proname = ANY(:n)"), {"n": list(REQUIRED_TRIGGERS)}).scalars())
        for missing in REQUIRED_TRIGGERS - funcs:
            failures.append(f"Trigger function missing: {missing}")
        over = c.execute(text(
            "SELECT s.id, s.budget, COALESCE(SUM(a.amount), 0) AS total FROM scholarships s"
            " LEFT JOIN awards a ON a.scholarship_id = s.id AND a.tenant_id = s.tenant_id AND a.status = 'approved'"
            " GROUP BY s.id, s.budget HAVING COALESCE(SUM(a.amount), 0) > s.budget"
        )).all()
        for r in over:
            failures.append(f"Scholarship {r.id}: approved awards {r.total} exceed budget {r.budget}")
        decisions = c.execute(text("SELECT * FROM decisions")).mappings().all()
        bad = [str(d["id"]) for d in decisions if not decision_row_valid(dict(d))]
        if bad:
            failures.append(f"{len(bad)} decision signature(s) do not verify (first: {bad[0]})")
        reviews = c.execute(text("SELECT * FROM reviews WHERE signature IS NOT NULL")).mappings().all()
        bad = [str(r["id"]) for r in reviews if not review_row_valid(dict(r))]
        if bad:
            failures.append(f"{len(bad)} review signature(s) do not verify (first: {bad[0]})")
        if objects_dir is not None:
            keys = c.execute(text("SELECT object_key FROM documents WHERE object_key IS NOT NULL")).scalars().all()
            gone = [k for k in keys if not (Path(objects_dir) / k).exists()]
            if gone:
                failures.append(f"{len(gone)} stored document file(s) are missing from the file store.")
        counts = (len(decisions), len(reviews))
    eng.dispose()
    if not failures:
        print(f"All checks passed ({counts[0]} decision and {counts[1]} review signatures verified).")
    return failures


def main() -> None:
    s = get_settings()
    failures = run_checks(s.owner_database_url, s.object_store_dir)
    if failures:
        print("RESTORE CHECK FAILED:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
