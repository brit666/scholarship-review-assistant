"""Award plans, version-checked committee decisions, approval and exports (sections 9.5, 9.6, I2, I5, I10)."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from app import audit
from app.db import Ctx
from app.domain.allocation import Candidate, allocate
from app.domain.state_machine import check_plan_transition
from app.errors import BudgetExceeded, Conflict, NotFound, StaleVersion
from app.security.crypto import canonical_json, sha256_hex
from app.services.common import get_application, get_scholarship, money, transition_application
from app.services.jobs import JobFailure, create_job
from app.services.signing import decision_row_valid, sign_and_store_decision

POLICY_VERSION = "allocation-policy-v1"


def _approved_total(ctx: Ctx, scholarship_id: uuid.UUID) -> Decimal:
    return ctx.conn.execute(
        text("SELECT COALESCE(SUM(amount), 0) FROM awards WHERE tenant_id = :t AND scholarship_id = :s"
             " AND status = 'approved'"),
        {"t": ctx.tenant_id, "s": scholarship_id},
    ).scalar_one()


# ----- request + job -----


def request_plan(ctx: Ctx, scholarship_id: uuid.UUID, snapshot_id: uuid.UUID, idempotency_key: str | None) -> dict[str, Any]:
    get_scholarship(ctx, scholarship_id)
    snap = ctx.conn.execute(
        text("SELECT id FROM scores_snapshots WHERE id = :i AND tenant_id = :t AND scholarship_id = :s"),
        {"i": snapshot_id, "t": ctx.tenant_id, "s": scholarship_id},
    ).first()
    if snap is None:
        raise NotFound("Scores snapshot not found for this scholarship.")
    job = create_job(
        ctx, "award_plan", str(snapshot_id),
        {"scholarship_id": str(scholarship_id), "snapshot_id": str(snapshot_id), "plan_id": str(uuid.uuid4())},
        idempotency_key, auto_key=f"award_plan:{snapshot_id}",
    )
    return {"plan_id": job["params"]["plan_id"], "job_id": job["job_id"]}


def run_plan_job(ctx: Ctx, job: dict[str, Any]) -> dict[str, Any]:
    params = job["params"]
    scholarship_id, snapshot_id, plan_id = (uuid.UUID(params[k]) for k in ("scholarship_id", "snapshot_id", "plan_id"))
    sch = get_scholarship(ctx, scholarship_id, lock=True)  # serialises planning/approval for this scholarship
    existing = ctx.conn.execute(
        text("SELECT id FROM award_plans WHERE tenant_id = :t AND reviewed_scores_snapshot = :s AND kind = 'allocation'"),
        {"t": ctx.tenant_id, "s": snapshot_id},
    ).scalar()
    if existing is not None:  # replay: the plan already exists, apply nothing twice
        return {"plan_id": str(existing)}
    snap = ctx.conn.execute(
        text("SELECT payload, payload_hash FROM scores_snapshots WHERE id = :i AND tenant_id = :t"),
        {"i": snapshot_id, "t": ctx.tenant_id},
    ).mappings().one()
    entries = snap["payload"]["applications"]
    for e in entries:  # the snapshot must still describe reality
        row = get_application(ctx, uuid.UUID(e["application_id"]), lock=True)
        if row["status"] != "reviewed" or row["version"] != e["application_version"]:
            raise JobFailure("SNAPSHOT_STALE")
    policy = sch["rules"].get("allocation_policy", "stop_at_first_unfit")
    cap = sch["rules"].get("cap_per_award")
    plan = allocate(
        [Candidate(e["application_id"], Decimal(e["mean_score"]), Decimal(e["requested_amount"]), e["submitted_at"])
         for e in entries],
        sch["budget"], policy, money(cap) if cap is not None else None,
    )
    items = [i.to_json() for i in plan.items]
    input_hash = sha256_hex(canonical_json({
        "snapshot_hash": snap["payload_hash"], "budget": str(sch["budget"]), "policy": policy,
        "cap": str(cap), "rule_version": sch["rule_version"],
    }))
    ctx.conn.execute(
        text("INSERT INTO award_plans (id, tenant_id, actor, scholarship_id, reviewed_scores_snapshot, kind, status,"
             " total, input_hash, rule_version, policy_version, items)"
             " VALUES (:id, :t, :a, :s, :snap, 'allocation', 'proposed', :tot, :h, :rv, :pv, CAST(:items AS jsonb))"),
        {"id": plan_id, "t": ctx.tenant_id, "a": ctx.actor, "s": scholarship_id, "snap": snapshot_id,
         "tot": plan.total, "h": input_hash, "rv": sch["rule_version"], "pv": f"{POLICY_VERSION}:{policy}",
         "items": json.dumps(items)},
    )
    for item in plan.items:
        if item.funded:
            ctx.conn.execute(
                text("INSERT INTO awards (tenant_id, actor, scholarship_id, application_id, amount, status, plan_id,"
                     " reason, rule_version, scores_snapshot_id)"
                     " VALUES (:t, :a, :s, :app, :amt, 'proposed', :p, CAST(:r AS jsonb), :rv, :snap)"),
                {"t": ctx.tenant_id, "a": ctx.actor, "s": scholarship_id, "app": uuid.UUID(item.application_id),
                 "amt": item.amount, "p": plan_id, "r": json.dumps(item.to_json()), "rv": sch["rule_version"],
                 "snap": snapshot_id},
            )
        transition_application(ctx, uuid.UUID(item.application_id), "proposed")
    audit.write(ctx, "award_plan.create", "award_plan", plan_id, None, {"total": str(plan.total), "input_hash": input_hash})
    return {"plan_id": str(plan_id)}


# ----- decisions -----


def decide_application(
    ctx: Ctx, application_id: uuid.UUID, decision: str, reason: str, expected_version: int | None
) -> dict[str, Any]:
    """Committee decision on one application. The single place where proposed/appealed applications resolve."""
    app = get_application(ctx, application_id, lock=True)
    sch = get_scholarship(ctx, app["scholarship_id"], lock=True)  # budget serialisation (I2)
    if expected_version is not None and app["version"] != expected_version:
        raise StaleVersion(app["version"])
    status = app["status"]
    if status == "proposed":
        award = ctx.conn.execute(
            text("SELECT id, amount FROM awards WHERE tenant_id = :t AND application_id = :a AND status = 'proposed'"),
            {"t": ctx.tenant_id, "a": application_id},
        ).mappings().first()
        if decision == "approve":
            if award is None:
                raise Conflict("This application has no proposed award; it can only be rejected.")
            if _approved_total(ctx, sch["id"]) + award["amount"] > sch["budget"]:
                raise BudgetExceeded("Approved awards would exceed the scholarship budget.")
            new_version = transition_application(ctx, application_id, "approved", expected_version)
            ctx.conn.execute(  # DB trigger re-checks the budget under the scholarship row lock
                text("UPDATE awards SET status = 'approved', approved_by = :a, approved_version = :v, actor = :a,"
                     " version = version + 1 WHERE id = :i AND tenant_id = :t"),
                {"a": ctx.actor, "v": new_version, "i": award["id"], "t": ctx.tenant_id},
            )
        else:
            new_version = transition_application(ctx, application_id, "rejected", expected_version)
            if award is not None:
                ctx.conn.execute(
                    text("UPDATE awards SET status = 'withdrawn', actor = :a, version = version + 1"
                         " WHERE id = :i AND tenant_id = :t"),
                    {"a": ctx.actor, "i": award["id"], "t": ctx.tenant_id},
                )
    elif status == "appealed":
        if decision == "approve":
            new_version = transition_application(ctx, application_id, "approved", expected_version)
            _create_appeal_award(ctx, app, sch, new_version)
        else:
            new_version = transition_application(ctx, application_id, "rejected_final", expected_version)
        ctx.conn.execute(
            text("UPDATE appeals SET status = 'decided', actor = :a, version = version + 1"
                 " WHERE application_id = :i AND tenant_id = :t"),
            {"a": ctx.actor, "i": application_id, "t": ctx.tenant_id},
        )
    else:
        target = "approved" if decision == "approve" else "rejected"
        transition_application(ctx, application_id, target, expected_version)  # raises InvalidTransition (409)
        raise AssertionError("unreachable")  # pragma: no cover
    decision_id = sign_and_store_decision(
        ctx, "application", application_id, decision, reason, new_version, sch["rule_version"]
    )
    audit.write(ctx, f"decision.{decision}", "application", application_id, None, {"decision_id": str(decision_id)})
    return {"decision_id": str(decision_id), "approved_version": new_version}


def _create_appeal_award(ctx: Ctx, app: dict[str, Any], sch: dict[str, Any], new_version: int) -> None:
    plan = ctx.conn.execute(
        text("SELECT id, reviewed_scores_snapshot, items FROM award_plans WHERE tenant_id = :t AND scholarship_id = :s"
             " AND kind = 'allocation' AND items @> CAST(:needle AS jsonb) ORDER BY created_at DESC LIMIT 1"),
        {"t": ctx.tenant_id, "s": sch["id"], "needle": json.dumps([{"application_id": str(app["id"])}])},
    ).mappings().first()
    if plan is None:
        raise Conflict("No allocation plan covers this application.")
    original = next(i for i in plan["items"] if i["application_id"] == str(app["id"]))
    cap = sch["rules"].get("cap_per_award")
    amount = min(app["requested_amount"], money(cap)) if cap is not None else app["requested_amount"]
    remaining = sch["budget"] - _approved_total(ctx, sch["id"])
    if amount <= 0 or amount > remaining:
        raise BudgetExceeded("The remaining budget cannot fund this appeal.", remaining_budget=str(remaining))
    reason = {"basis": "appeal", "original_rank": original["rank"], "score": original["score"],
              "policy": original["policy"], "remaining_budget_before": str(remaining)}
    appeal_plan_id = uuid.uuid4()
    ctx.conn.execute(
        text("INSERT INTO award_plans (id, tenant_id, actor, scholarship_id, reviewed_scores_snapshot, kind, status,"
             " total, input_hash, rule_version, policy_version, items)"
             " VALUES (:id, :t, :a, :s, :snap, 'appeal', 'approved', :tot, :h, :rv, :pv, CAST(:items AS jsonb))"),
        {"id": appeal_plan_id, "t": ctx.tenant_id, "a": ctx.actor, "s": sch["id"], "snap": plan["reviewed_scores_snapshot"],
         "tot": amount, "h": sha256_hex(canonical_json({"appeal_of": str(plan["id"]), "application": str(app["id"])})),
         "rv": sch["rule_version"], "pv": POLICY_VERSION + ":appeal", "items": json.dumps([{**reason, "application_id": str(app["id"]), "amount": str(amount)}])},
    )
    ctx.conn.execute(
        text("INSERT INTO awards (tenant_id, actor, scholarship_id, application_id, amount, status, approved_by,"
             " approved_version, plan_id, reason, rule_version, scores_snapshot_id)"
             " VALUES (:t, :a, :s, :app, :amt, 'approved', :a, :v, :p, CAST(:r AS jsonb), :rv, :snap)"),
        {"t": ctx.tenant_id, "a": ctx.actor, "s": sch["id"], "app": app["id"], "amt": amount, "v": new_version,
         "p": appeal_plan_id, "r": json.dumps(reason), "rv": sch["rule_version"], "snap": plan["reviewed_scores_snapshot"]},
    )


def approve_plan(ctx: Ctx, plan_id: uuid.UUID, expected_version: int) -> dict[str, Any]:
    head = ctx.conn.execute(
        text("SELECT scholarship_id FROM award_plans WHERE id = :i AND tenant_id = :t"),
        {"i": plan_id, "t": ctx.tenant_id},
    ).first()
    if head is None:
        raise NotFound("Award plan not found.")
    sch = get_scholarship(ctx, head[0], lock=True)  # lock order: scholarship, then plan, then applications
    plan = ctx.conn.execute(
        text("SELECT * FROM award_plans WHERE id = :i AND tenant_id = :t FOR UPDATE"), {"i": plan_id, "t": ctx.tenant_id}
    ).mappings().one()
    if plan["version"] != expected_version:
        raise StaleVersion(plan["version"])  # a concurrent approver already won (I5)
    check_plan_transition(plan["status"], "approved")
    funded_total = sum((Decimal(i["amount"]) for i in plan["items"]), Decimal(0))
    if _approved_total(ctx, sch["id"]) + funded_total > sch["budget"]:
        raise BudgetExceeded("Approving this plan would exceed the scholarship budget.")
    decisions = []
    for item in plan["items"]:
        funded = Decimal(item["amount"]) > 0
        reason = (
            f"Funded under {item['policy']}: rank {item['rank']}, score {item['score']}, "
            f"remaining budget before {item['remaining_budget_before']}"
            if funded else
            f"Not funded ({item['outcome']}) under {item['policy']}: rank {item['rank']}, score {item['score']}, "
            f"remaining budget before {item['remaining_budget_before']}"
        )
        decisions.append(decide_application(
            ctx, uuid.UUID(item["application_id"]), "approve" if funded else "reject", reason, None
        ))
    updated = ctx.conn.execute(
        text("UPDATE award_plans SET status = 'approved', version = version + 1, actor = :a"
             " WHERE id = :i AND tenant_id = :t AND version = :v RETURNING version"),
        {"a": ctx.actor, "i": plan_id, "t": ctx.tenant_id, "v": expected_version},
    ).first()
    if updated is None:
        raise StaleVersion(plan["version"])
    ctx.conn.execute(
        text("UPDATE scholarships SET status = 'allocated', version = version + 1, actor = :a"
             " WHERE id = :i AND tenant_id = :t"), {"a": ctx.actor, "i": sch["id"], "t": ctx.tenant_id})
    audit.write(ctx, "award_plan.approve", "award_plan", plan_id, {"version": expected_version}, {"version": updated[0]})
    return {"plan_id": str(plan_id), "version": updated[0], "decision_ids": [d["decision_id"] for d in decisions]}


def get_plan_view(ctx: Ctx, plan_id: uuid.UUID) -> dict[str, Any]:
    row = ctx.conn.execute(
        text("SELECT * FROM award_plans WHERE id = :i AND tenant_id = :t"), {"i": plan_id, "t": ctx.tenant_id}
    ).mappings().first()
    if row is None:
        raise NotFound("Award plan not found.")
    return {"id": str(row["id"]), "scholarship_id": str(row["scholarship_id"]), "status": row["status"],
            "version": row["version"], "total": str(row["total"]), "kind": row["kind"], "items": row["items"],
            "reviewed_scores_snapshot": str(row["reviewed_scores_snapshot"]), "rule_version": row["rule_version"],
            "policy_version": row["policy_version"], "input_hash": row["input_hash"]}


def list_plans(ctx: Ctx, scholarship_id: uuid.UUID) -> list[dict[str, Any]]:
    ids = ctx.conn.execute(
        text("SELECT id FROM award_plans WHERE tenant_id = :t AND scholarship_id = :s ORDER BY created_at, id"),
        {"t": ctx.tenant_id, "s": scholarship_id},
    ).scalars().all()
    return [get_plan_view(ctx, i) for i in ids]


def export_plan(ctx: Ctx, plan_id: uuid.UUID) -> dict[str, Any]:
    """Approved export: binds input hash, rule/policy version, output revision; signatures re-verified."""
    plan = get_plan_view(ctx, plan_id)
    if plan["status"] != "approved":
        raise Conflict("Only approved plans can be exported.")
    awards = ctx.conn.execute(
        text("SELECT id, application_id, amount, status, reason, approved_version FROM awards"
             " WHERE tenant_id = :t AND plan_id = :p ORDER BY id"), {"t": ctx.tenant_id, "p": plan_id},
    ).mappings().all()
    app_ids = [i["application_id"] for i in plan["items"]]
    decisions = ctx.conn.execute(
        text("SELECT * FROM decisions WHERE tenant_id = :t AND resource_type = 'application'"
             " AND resource_id = ANY(CAST(:ids AS uuid[])) ORDER BY signed_at, id"),
        {"t": ctx.tenant_id, "ids": app_ids},
    ).mappings().all()
    return {
        "plan": plan,
        "awards": [{"id": str(a["id"]), "application_id": str(a["application_id"]), "amount": str(a["amount"]),
                    "status": a["status"], "reason": a["reason"], "approved_version": a["approved_version"]} for a in awards],
        "decisions": [{"id": str(d["id"]), "resource_id": str(d["resource_id"]), "decision": d["decision"],
                       "approved_version": d["approved_version"], "signer_key_id": d["signer_key_id"],
                       "signed_payload_hash": d["signed_payload_hash"], "signature_valid": decision_row_valid(dict(d))}
                      for d in decisions],
        "input_hash": plan["input_hash"], "rule_version": plan["rule_version"], "policy_version": plan["policy_version"],
        "model_version": None, "output_revision": plan["version"],
    }


def public_awards(conn: Any, scholarship_id: uuid.UUID) -> list[dict[str, Any]]:
    """Allowlist serializer: award reference, programme, amount. Nothing about the applicant (I7)."""
    rows = conn.execute(text("SELECT * FROM public_awards(:s)"), {"s": scholarship_id}).mappings().all()
    return [{"award_ref": r["award_ref"], "programme": r["programme"], "amount": str(r["amount"])} for r in rows]
