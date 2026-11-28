"""Append-only audit writer. Always called inside the same transaction as the change it records."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text

from app.db import Ctx
from app.security.crypto import canonical_json, sha256_hex


def hash_state(value: Any) -> str | None:
    return None if value is None else sha256_hex(canonical_json(value))


def write(
    ctx: Ctx,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID | str | None,
    before: Any = None,
    after: Any = None,
) -> None:
    """Only hashes of states are stored, never document text or evidence (privacy, section 13)."""
    ctx.conn.execute(
        text(
            "INSERT INTO audit_events (tenant_id, actor, action, resource_type, resource_id, before_hash, after_hash,"
            " request_id) VALUES (:t, :a, :action, :rt, :rid, :bh, :ah, :req)"
        ),
        {
            "t": ctx.tenant_id,
            "a": ctx.actor,
            "action": action,
            "rt": resource_type,
            "rid": resource_id,
            "bh": hash_state(before),
            "ah": hash_state(after),
            "req": ctx.request_id,
        },
    )
