"""Scholarships, users and conflict declarations."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text

from app import audit
from app.db import Ctx
from app.domain.allocation import POLICIES
from app.domain.eligibility import RuleError, validate_rules
from app.domain.scoring import ScoreError, validate_rubric
from app.errors import Forbidden, InvalidInput, NotFound
from app.security import auth
from app.services.common import get_application, get_scholarship, money

# ----- scholarships -----


def create_scholarship(ctx: Ctx, body: dict[str, Any]) -> dict[str, Any]:
    rules, rubric = body["rules"], body["rubric"]
    try:
        validate_rules(rules)
        validate_rubric(rubric)
    except (RuleError, ScoreError) as exc:
        raise InvalidInput(str(exc)) from exc
    if rules.get("allocation_policy", "stop_at_first_unfit") not in POLICIES:
        raise InvalidInput(f"rules.allocation_policy must be one of {POLICIES}")
    cap = rules.get("cap_per_award")
    if cap is not None:
        try:
            if money(cap) <= 0:
                raise ValueError
        except (ValueError, ArithmeticError):
            raise InvalidInput("rules.cap_per_award must be a positive amount") from None
    sid = ctx.conn.execute(
        text(
            "INSERT INTO scholarships (tenant_id, actor, name, rule_version, budget, status, rules, rubric, mask_fields)"
            " VALUES (:t, :a, :n, :rv, :b, 'open', CAST(:rules AS jsonb), CAST(:rubric AS jsonb), CAST(:m AS jsonb))"
            " RETURNING id"
        ),
        {
            "t": ctx.tenant_id, "a": ctx.actor, "n": body["name"], "rv": body["rule_version"],
            "b": money(body["budget"]), "rules": json.dumps(rules), "rubric": json.dumps(rubric),
            "m": json.dumps(body.get("mask_fields", [])),
        },
    ).scalar_one()
    audit.write(ctx, "scholarship.create", "scholarship", sid, None, {"rule_version": body["rule_version"]})
    return scholarship_view(get_scholarship(ctx, sid))


def scholarship_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]), "name": row["name"], "rule_version": row["rule_version"], "budget": str(row["budget"]),
        "status": row["status"], "rules": row["rules"], "rubric": row["rubric"], "mask_fields": row["mask_fields"],
        "version": row["version"],
    }


def list_scholarships(ctx: Ctx) -> list[dict[str, Any]]:
    rows = ctx.conn.execute(
        text("SELECT * FROM scholarships WHERE tenant_id = :t ORDER BY created_at, id"), {"t": ctx.tenant_id}
    ).mappings()
    if ctx.role == "applicant":  # applicants see only open scholarships and only what they need to apply
        return [
            {"id": str(r["id"]), "name": r["name"], "rule_version": r["rule_version"]}
            for r in rows if r["status"] == "open"
        ]
    return [scholarship_view(dict(r)) for r in rows]


def get_scholarship_view(ctx: Ctx, scholarship_id: uuid.UUID) -> dict[str, Any]:
    return scholarship_view(get_scholarship(ctx, scholarship_id))


# ----- users -----


def create_user(ctx: Ctx, email: str, password: str, role: str) -> dict[str, Any]:
    uid = auth.create_user(ctx, email, password, role)
    return {"id": str(uid), "email": email, "role": role}


def list_users(ctx: Ctx) -> list[dict[str, Any]]:
    rows = ctx.conn.execute(
        text("SELECT id, email, role, active FROM users WHERE tenant_id = :t ORDER BY email"), {"t": ctx.tenant_id}
    ).mappings()
    return [{"id": str(r["id"]), "email": r["email"], "role": r["role"], "active": r["active"]} for r in rows]


# ----- conflicts -----


def declare_conflict(
    ctx: Ctx, reviewer_id: uuid.UUID, application_id: uuid.UUID | None, applicant_ref: str | None, reason: str
) -> dict[str, Any]:
    if application_id is None and not applicant_ref:
        raise InvalidInput("Provide application_id or applicant_ref.")
    if ctx.role == "reviewer" and reviewer_id != ctx.actor:
        raise Forbidden("Reviewers may only declare their own conflicts.")
    reviewer = ctx.conn.execute(
        text("SELECT role FROM users WHERE id = :i AND tenant_id = :t"), {"i": reviewer_id, "t": ctx.tenant_id}
    ).first()
    if reviewer is None or reviewer[0] != "reviewer":
        raise NotFound("Reviewer not found.")
    if application_id is not None:
        get_application(ctx, application_id)
    cid = ctx.conn.execute(
        text(
            "INSERT INTO conflicts (tenant_id, actor, reviewer_id, application_id, applicant_ref, reason, declared_by)"
            " VALUES (:t, :a, :r, :app, :ref, :why, :a) RETURNING id"
        ),
        {"t": ctx.tenant_id, "a": ctx.actor, "r": reviewer_id, "app": application_id, "ref": applicant_ref, "why": reason},
    ).scalar_one()
    audit.write(ctx, "conflict.declare", "conflict", cid, None, {"reviewer_id": str(reviewer_id)})
    return {"id": str(cid), "reviewer_id": str(reviewer_id), "application_id": str(application_id) if application_id else None,
            "applicant_ref": applicant_ref, "reason": reason}


def list_conflicts(ctx: Ctx) -> list[dict[str, Any]]:
    rows = ctx.conn.execute(
        text("SELECT * FROM conflicts WHERE tenant_id = :t ORDER BY declared_at, id"), {"t": ctx.tenant_id}
    ).mappings()
    return [
        {"id": str(r["id"]), "reviewer_id": str(r["reviewer_id"]),
         "application_id": str(r["application_id"]) if r["application_id"] else None,
         "applicant_ref": r["applicant_ref"], "reason": r["reason"]}
        for r in rows
    ]

