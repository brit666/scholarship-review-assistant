"""One-shot, idempotent first-start: preflight -> keys -> migrations -> default tenant -> first admin.

Run by the `init` compose service. Every failure prints a plain-English message saying what to fix.
"""

from __future__ import annotations

import sys
import time
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.config import Settings, get_settings
from app.security.auth import MIN_PASSWORD_LENGTH, hash_password
from app.security.keys import ensure_keys


def preflight(s: Settings, admin_exists: bool) -> list[str]:
    """Return one plain-English line per problem, including the selected AI provider's key."""
    problems = []
    if not s.api_domain.strip():
        problems.append("API_DOMAIN is empty. Put the hostname that points at this machine into .env.")
    if not s.cors_origins:
        problems.append("FRONTEND_ORIGINS is empty. Put the address where the frontend is hosted into .env "
                        "(for example https://yourname.github.io, no path, no trailing slash).")
    if "*" in s.cors_origins:
        problems.append("FRONTEND_ORIGINS must list exact origins; '*' is not allowed.")
    provider = s.ai_provider.strip().lower()
    if provider == "gemini" and not s.gemini_api_key.strip():
        problems.append("GEMINI_API_KEY is empty. Get a key from Google AI Studio and paste it into .env "
                        "(or set AI_PROVIDER=openrouter and fill OPENROUTER_API_KEY and OPENROUTER_MODEL).")
    elif provider == "openrouter":
        if not s.openrouter_api_key.strip():
            problems.append("OPENROUTER_API_KEY is empty. It is required when AI_PROVIDER=openrouter.")
        if not s.openrouter_model.strip():
            problems.append("OPENROUTER_MODEL is empty. It is required when AI_PROVIDER=openrouter.")
    elif provider not in ("gemini", "openrouter", "ollama"):
        problems.append("AI_PROVIDER must be gemini, openrouter or ollama.")
    if not admin_exists:
        if not s.admin_email.strip():
            problems.append("ADMIN_EMAIL is empty. It is needed once, to create the first admin account.")
        if len(s.admin_password) < MIN_PASSWORD_LENGTH:
            problems.append(f"ADMIN_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters.")
    return problems


def _wait_for_db(url: str, attempts: int = 30) -> Any:
    engine = create_engine(url)
    for _ in range(attempts):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return engine
        except Exception:
            time.sleep(2)
    print("The database did not become ready in time. Check `docker compose logs db`.", file=sys.stderr)
    raise SystemExit(1)


def run_migrations(owner_url: str) -> None:
    import os

    os.environ["ALEMBIC_URL"] = owner_url
    command.upgrade(Config("alembic.ini"), "head")


def ensure_tenant_and_admin(engine: Any, s: Settings) -> None:
    with engine.begin() as conn:  # owner role: creating the very first rows happens before any tenant context exists
        tenant = conn.execute(text("SELECT id FROM tenants ORDER BY created_at, id LIMIT 1")).scalar()
        if tenant is None:
            tenant = conn.execute(
                text("INSERT INTO tenants (name) VALUES (:n) RETURNING id"), {"n": s.default_tenant_name}
            ).scalar_one()
        has_admin = conn.execute(text("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1")).first()
        if has_admin:
            return  # later edits to ADMIN_EMAIL/ADMIN_PASSWORD never overwrite an existing admin
        conn.execute(
            text("INSERT INTO users (tenant_id, email, password_hash, role) VALUES (:t, :e, :p, 'admin')"),
            {"t": tenant, "e": s.admin_email.strip(), "p": hash_password(s.admin_password)},
        )
        print(f"Created the first admin account for {s.admin_email.strip()}.")


def main() -> None:
    s = get_settings()
    engine = _wait_for_db(s.owner_database_url)
    run_migrations(s.owner_database_url)
    with engine.connect() as conn:
        admin_exists = conn.execute(text("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1")).first() is not None
    problems = preflight(s, admin_exists)
    if problems:
        print("Cannot start. Please fix these values in your .env file:\n", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        raise SystemExit(1)
    if ensure_keys(s.secrets_dir):
        print("Generated encryption and signing keys (stored in the secrets volume; back them up with the database).")
    ensure_tenant_and_admin(engine, s)
    print("Init complete.")


if __name__ == "__main__":
    main()
