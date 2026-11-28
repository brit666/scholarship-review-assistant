"""Opaque bearer tokens and argon2id passwords (CLAUDE.md sections 12-13). No cookies, so no CSRF surface."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import text

from app.audit import write as audit
from app.config import get_settings
from app.db import Ctx, plain_conn, tenant_ctx
from app.errors import Conflict, Unauthenticated

_ph = PasswordHasher()  # argon2id by default
_DUMMY_HASH = _ph.hash("not-a-real-password")  # equalises timing for unknown emails
MIN_PASSWORD_LENGTH = 12


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str
    token_id: uuid.UUID


def hash_password(password: str) -> str:
    return _ph.hash(password)


def _verify(stored: str, password: str) -> bool:
    try:
        return _ph.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(email: str, password: str, tenant_id: uuid.UUID | None, request_id: str | None = None) -> dict[str, object]:
    """Raises Unauthenticated with one generic message for every failure (no user enumeration)."""
    s = get_settings()
    generic = Unauthenticated("Invalid email or password.")
    with plain_conn() as conn:
        rows = conn.execute(text("SELECT * FROM auth_users_by_email(:e)"), {"e": email}).mappings().all()
    candidates = [r for r in rows if tenant_id is None or r["tenant_id"] == tenant_id]
    if len(candidates) != 1:
        _verify(_DUMMY_HASH, password)
        raise generic
    user = candidates[0]
    now = datetime.now(UTC)
    if user["locked_until"] is not None and user["locked_until"] > now:
        _verify(_DUMMY_HASH, password)
        raise Unauthenticated("Too many failed attempts. Try again later.")
    ok = _verify(user["password_hash"], password) and user["active"]
    with plain_conn() as conn:
        conn.execute(
            text("SELECT auth_note_login(:u, :ok, :m, :s)"),
            {"u": user["id"], "ok": ok, "m": s.login_max_failures, "s": s.login_lock_seconds},
        )
    if not ok:
        raise generic
    token = secrets.token_urlsafe(32)  # 256 random bits
    expires = now + timedelta(minutes=s.token_ttl_minutes)
    with tenant_ctx(user["tenant_id"], user["id"], user["role"], request_id) as ctx:
        ctx.conn.execute(
            text(
                "INSERT INTO auth_tokens (tenant_id, user_id, token_hash, expires_at, actor)"
                " VALUES (:t, :u, :h, :e, :u)"
            ),
            {"t": user["tenant_id"], "u": user["id"], "h": hash_token(token), "e": expires},
        )
        audit(ctx, "login", "user", user["id"])
    return {"token": token, "expires_at": expires.isoformat(), "role": user["role"]}


def authenticate(token: str) -> Principal:
    with plain_conn() as conn:
        row = conn.execute(text("SELECT * FROM auth_token_lookup(:h)"), {"h": hash_token(token)}).mappings().first()
    if row is None or row["revoked_at"] is not None or row["expires_at"] <= datetime.now(UTC) or not row["active"]:
        raise Unauthenticated("Invalid or expired token.")
    return Principal(row["user_id"], row["tenant_id"], row["role"], row["token_id"])


def logout(ctx: Ctx, token_id: uuid.UUID) -> None:
    ctx.conn.execute(
        text("UPDATE auth_tokens SET revoked_at = now(), actor = :a WHERE id = :i AND tenant_id = :t"),
        {"a": ctx.actor, "i": token_id, "t": ctx.tenant_id},
    )
    audit(ctx, "logout", "user", ctx.actor)


def create_user(ctx: Ctx, email: str, password: str, role: str) -> uuid.UUID:
    if len(password) < MIN_PASSWORD_LENGTH:
        from app.errors import InvalidInput

        raise InvalidInput(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    row = ctx.conn.execute(
        text(
            "INSERT INTO users (tenant_id, email, password_hash, role, actor) VALUES (:t, :e, :p, :r, :a)"
            " ON CONFLICT DO NOTHING RETURNING id"
        ),
        {"t": ctx.tenant_id, "e": email.strip(), "p": hash_password(password), "r": role, "a": ctx.actor},
    ).first()
    if row is None:
        raise Conflict("That email is already registered.")
    audit(ctx, "create_user", "user", row[0], None, {"role": role})
    return row[0]


def default_tenant_id() -> uuid.UUID:
    with plain_conn() as conn:
        tid = conn.execute(text("SELECT auth_default_tenant()")).scalar()
    if tid is None:
        raise Conflict("No tenant exists yet; the init service has not run.")
    return tid
