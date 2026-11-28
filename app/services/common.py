"""Shared service helpers: row loading, version-checked transitions (9.6), encryption of stored evidence."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from app import audit
from app.db import Ctx
from app.domain.state_machine import check_application_transition
from app.errors import NotFound, StaleVersion
from app.security.crypto import decrypt_json, encrypt_json, make_aad
from app.security.keys import get_keys


def money(value: Decimal | str | int | float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def seal(ctx: Ctx, resource_type: str, resource_id: uuid.UUID, value: Any) -> bytes:
    return encrypt_json(get_keys().data_key, value, make_aad(str(ctx.tenant_id), resource_type, str(resource_id)))


def unseal(ctx: Ctx, resource_type: str, resource_id: uuid.UUID, blob: bytes) -> Any:
    return decrypt_json(get_keys().data_key, bytes(blob), make_aad(str(ctx.tenant_id), resource_type, str(resource_id)))


def get_application(ctx: Ctx, application_id: uuid.UUID, lock: bool = False) -> dict[str, Any]:
    row = (
        ctx.conn.execute(
            text(
                "SELECT * FROM scholarship_applications WHERE id = :i AND tenant_id = :t"
                + (" FOR UPDATE" if lock else "")
            ),
            {"i": application_id, "t": ctx.tenant_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound("Application not found.")
    return dict(row)


def get_scholarship(ctx: Ctx, scholarship_id: uuid.UUID, lock: bool = False) -> dict[str, Any]:
    row = (
        ctx.conn.execute(
            text("SELECT * FROM scholarships WHERE id = :i AND tenant_id = :t" + (" FOR UPDATE" if lock else "")),
            {"i": scholarship_id, "t": ctx.tenant_id},
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound("Scholarship not found.")
    return dict(row)


def transition_application(
    ctx: Ctx, application_id: uuid.UUID, target: str, expected_version: int | None = None, extra_sets: str = "",
    extra_params: dict[str, Any] | None = None,
) -> int:
    """Lock the row, check the state machine, then compare-and-swap on version. Returns the new version (I5)."""
    row = get_application(ctx, application_id, lock=True)
    if expected_version is not None and row["version"] != expected_version:
        raise StaleVersion(row["version"])
    check_application_transition(row["status"], target)
    updated = ctx.conn.execute(
        text(
            "UPDATE scholarship_applications SET status = :s, version = version + 1, actor = :a"
            + extra_sets
            + " WHERE id = :i AND tenant_id = :t AND version = :v RETURNING version"
        ),
        {"s": target, "a": ctx.actor, "i": application_id, "t": ctx.tenant_id, "v": row["version"], **(extra_params or {})},
    ).first()
    if updated is None:
        raise StaleVersion(row["version"])
    audit.write(
        ctx, f"application.{row['status']}->{target}", "application", application_id,
        {"status": row["status"], "version": row["version"]}, {"status": target, "version": updated[0]},
    )
    return int(updated[0])
