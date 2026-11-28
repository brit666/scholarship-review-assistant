"""Signing and verifying decisions and reviews (section 12). Verification is deterministic code only."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from app.db import Ctx
from app.security.crypto import build_payload, sign_payload, verify_decision
from app.security.keys import get_keys


def sign_and_store_decision(
    ctx: Ctx, resource_type: str, resource_id: uuid.UUID, decision: str, reason: str, approved_version: int,
    rule_version: str,
) -> uuid.UUID:
    keys = get_keys()
    assert ctx.actor is not None
    now = datetime.now(UTC)
    payload = build_payload(
        resource_type=resource_type, resource_id=str(resource_id), approved_version=approved_version,
        decision=decision, reason=reason, rule_version=rule_version, signer_id=str(ctx.actor), timestamp=now,
    )
    signature, payload_hash = sign_payload(keys.signing_private, payload)
    return ctx.conn.execute(
        text(
            "INSERT INTO decisions (tenant_id, actor, resource_type, resource_id, decision, reason, approved_version,"
            " rule_version, signer_id, signed_at, signature, signed_payload_hash, signer_key_id)"
            " VALUES (:t, :a, :rt, :rid, :d, :r, :v, :rv, :s, :at, :sig, :h, :k) RETURNING id"
        ),
        {
            "t": ctx.tenant_id, "a": ctx.actor, "rt": resource_type, "rid": resource_id, "d": decision, "r": reason,
            "v": approved_version, "rv": rule_version, "s": ctx.actor, "at": now, "sig": signature, "h": payload_hash,
            "k": keys.signing_key_id,
        },
    ).scalar_one()


def decision_row_valid(row: dict[str, Any]) -> bool:
    """Rebuild the payload from the stored columns; any altered column makes this False."""
    payload = build_payload(
        resource_type=row["resource_type"], resource_id=str(row["resource_id"]),
        approved_version=row["approved_version"], decision=row["decision"], reason=row["reason"],
        rule_version=row["rule_version"], signer_id=str(row["signer_id"]), timestamp=row["signed_at"],
    )
    return verify_decision(get_keys().signing_public, payload, row["signature"], row["signed_payload_hash"])


def review_payload(row: dict[str, Any]) -> dict[str, Any]:
    from app.security.crypto import canonical_json

    return build_payload(
        resource_type="review", resource_id=str(row["id"]), approved_version=row["version"], decision="scored",
        reason=canonical_json(row["scores"]).decode(), rule_version=row["rule_version"],
        signer_id=str(row["reviewer_id"]), timestamp=row["signed_at"],
    )


def review_row_valid(row: dict[str, Any]) -> bool:
    return verify_decision(get_keys().signing_public, review_payload(row), row["signature"], row["signed_payload_hash"])
