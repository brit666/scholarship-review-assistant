"""Application lifecycle: submit, read (object-level authorization), assign, score, compare, appeal, publish."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from app import audit
from app.config import get_settings
from app.db import Ctx
from app.domain.assignment import InfeasibleAssignment, Reviewer, assign
from app.domain.masking import mask
from app.domain.scoring import ScoreError, disagreement, validate_scores, weighted_total
from app.errors import Conflict, ConflictOfInterest, Forbidden, InvalidInput, NotFound
from app.security.crypto import build_payload, canonical_json, sha256_hex, sign_payload
from app.security.keys import get_keys
from app.services.common import (
    get_application,
    get_scholarship,
    money,
    seal,
    transition_application,
    unseal,
)

MAX_EVIDENCE_BYTES = 64 * 1024


def submit(ctx: Ctx, scholarship_id: uuid.UUID, evidence: dict[str, Any], requested_amount: Decimal) -> dict[str, Any]:
    sch = get_scholarship(ctx, scholarship_id)
    if sch["status"] != "open":
        raise Conflict("This scholarship is not open for applications.")
    if len(canonical_json(evidence)) > MAX_EVIDENCE_BYTES:
        raise InvalidInput("Evidence is too large.")
    app_id = uuid.uuid4()
    masked = mask(evidence, list(sch["mask_fields"]))
    assert ctx.actor is not None
    ctx.conn.execute(
        text(
            "INSERT INTO scholarship_applications (id, tenant_id, actor, scholarship_id, applicant_ref, applicant_user_id,"
            " evidence_enc, masked_view_enc, requested_amount, status)"
            " VALUES (:id, :t, :a, :s, :ref, :a, :ev, :mv, :amt, 'submitted')"
        ),
        {
            "id": app_id, "t": ctx.tenant_id, "a": ctx.actor, "s": scholarship_id, "ref": str(ctx.actor),
            "ev": seal(ctx, "application_evidence", app_id, evidence),
            "mv": seal(ctx, "application_masked_view", app_id, masked), "amt": money(requested_amount),
        },
    )
    audit.write(ctx, "application.submit", "application", app_id, None, {"status": "submitted"})
    from app.services import documents

    documents.request_suggestion(ctx, app_id)  # advisory only; a failure here is a manual route, never a blocker
    return {"id": str(app_id), "status": "submitted", "version": 1}


def _assignment(ctx: Ctx, application_id: uuid.UUID) -> dict[str, Any] | None:
    row = ctx.conn.execute(
        text("SELECT * FROM reviewer_assignments WHERE application_id = :a AND reviewer_id = :r AND tenant_id = :t"),
        {"a": application_id, "r": ctx.actor, "t": ctx.tenant_id},
    ).mappings().first()
    return dict(row) if row else None


def latest_decision(ctx: Ctx, application_id: uuid.UUID) -> dict[str, Any] | None:
    row = ctx.conn.execute(
        text(
            "SELECT id, decision, reason, approved_version, signed_at FROM decisions WHERE tenant_id = :t"
            " AND resource_type = 'application' AND resource_id = :i ORDER BY signed_at DESC LIMIT 1"
        ),
        {"t": ctx.tenant_id, "i": application_id},
    ).mappings().first()
    if row is None:
        return None
    return {"id": str(row["id"]), "decision": row["decision"], "reason": row["reason"],
            "approved_version": row["approved_version"]}


def get_view(ctx: Ctx, application_id: uuid.UUID) -> dict[str, Any]:
    """Object-level authorization (OWASP API1): role AND ownership/assignment."""
    row = get_application(ctx, application_id)
    base = {"id": str(row["id"]), "scholarship_id": str(row["scholarship_id"]), "status": row["status"],
            "version": row["version"]}
    if ctx.role == "applicant":
        if row["applicant_user_id"] != ctx.actor:
            raise Forbidden("This is not your application.")
        evidence = unseal(ctx, "application_evidence", row["id"], row["evidence_enc"])
        appeal = ctx.conn.execute(
            text("SELECT status FROM appeals WHERE application_id = :a AND tenant_id = :t"),
            {"a": application_id, "t": ctx.tenant_id},
        ).first()
        return {**base, "evidence": evidence, "requested_amount": str(row["requested_amount"]),
                "eligibility_result": row["eligibility_result"], "decision": latest_decision(ctx, application_id),
                "appeal_status": appeal[0] if appeal else None}
    if ctx.role == "reviewer":
        if _assignment(ctx, application_id) is None:
            raise Forbidden("You are not assigned to this application.")
        masked = unseal(ctx, "application_masked_view", row["id"], row["masked_view_enc"])
        # Reviewers must see what eligibility saw: GPA and income that a person confirmed from documents fill
        # the gaps the applicant left in the form. Only those mapped, non-identifying fields are added.
        from app.services.documents import confirmed_evidence  # local import: documents imports this package
        masked = confirmed_evidence(ctx, application_id, masked)
        audit.write(ctx, "application.read_masked", "application", application_id)
        rubric = get_scholarship(ctx, row["scholarship_id"])["rubric"]
        mine = ctx.conn.execute(
            text("SELECT weighted_total, signed_at FROM reviews WHERE application_id = :a AND reviewer_id = :r"
                 " AND tenant_id = :t"),
            {"a": application_id, "r": ctx.actor, "t": ctx.tenant_id},
        ).mappings().first()
        return {"id": base["id"], "scholarship_id": base["scholarship_id"], "status": base["status"],
                "version": base["version"], "masked_view": masked, "rubric": rubric,
                "my_review": None if mine is None else {"weighted_total": str(mine["weighted_total"]),
                                                        "signed_at": mine["signed_at"].isoformat()}}
    if ctx.role == "committee":
        evidence = unseal(ctx, "application_evidence", row["id"], row["evidence_enc"])
        audit.write(ctx, "application.read_evidence", "application", application_id)  # sensitive read (section 13)
        assigned = ctx.conn.execute(
            text("SELECT reviewer_id, status FROM reviewer_assignments WHERE application_id = :a AND tenant_id = :t"),
            {"a": application_id, "t": ctx.tenant_id},
        ).mappings().all()
        return {**base, "evidence": evidence, "requested_amount": str(row["requested_amount"]),
                "eligibility_result": row["eligibility_result"], "decision": latest_decision(ctx, application_id),
                "assignments": [{"reviewer_id": str(a["reviewer_id"]), "status": a["status"]} for a in assigned]}
    raise Forbidden("Your role may not read applications.")


def list_views(ctx: Ctx, scholarship_id: uuid.UUID | None = None, status: str | None = None) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"t": ctx.tenant_id, "u": ctx.actor, "s": scholarship_id, "st": status}
    if ctx.role == "applicant":
        sql = "SELECT * FROM scholarship_applications a WHERE a.tenant_id = :t AND a.applicant_user_id = :u"
    elif ctx.role == "reviewer":
        sql = ("SELECT a.* FROM scholarship_applications a JOIN reviewer_assignments r ON r.tenant_id = a.tenant_id"
               " AND r.application_id = a.id WHERE a.tenant_id = :t AND r.reviewer_id = :u")
    elif ctx.role == "committee":
        sql = "SELECT * FROM scholarship_applications a WHERE a.tenant_id = :t"
    else:
        raise Forbidden("Your role may not list applications.")
    sql += " AND (CAST(:s AS uuid) IS NULL OR a.scholarship_id = CAST(:s AS uuid))"
    sql += " AND (CAST(:st AS text) IS NULL OR a.status = CAST(:st AS text)) ORDER BY a.submitted_at, a.id"
    out = []
    for r in ctx.conn.execute(text(sql), params).mappings():
        item = {"id": str(r["id"]), "scholarship_id": str(r["scholarship_id"]), "status": r["status"],
                "version": r["version"]}
        if ctx.role != "reviewer":
            item["requested_amount"] = str(r["requested_amount"])
        out.append(item)
    return out


# ----- assignment -----


def assign_reviewers(ctx: Ctx, application_id: uuid.UUID) -> list[dict[str, str]]:
    s = get_settings()
    app = get_application(ctx, application_id, lock=True)
    if app["status"] != "eligible":
        # the state machine would reject it too; this gives a clearer message first
        raise Conflict(f"Application is {app['status']}; only eligible applications can be assigned.")
    reviewers = ctx.conn.execute(
        text("SELECT id FROM users WHERE tenant_id = :t AND role = 'reviewer' AND active ORDER BY id"),
        {"t": ctx.tenant_id},
    ).scalars().all()
    load = dict(
        ctx.conn.execute(
            text("SELECT reviewer_id, count(*) FROM reviewer_assignments WHERE tenant_id = :t AND status = 'assigned'"
                 " GROUP BY reviewer_id"),
            {"t": ctx.tenant_id},
        ).all()
    )
    conflict_rows = ctx.conn.execute(
        text("SELECT reviewer_id FROM conflicts WHERE tenant_id = :t AND (application_id = :a OR applicant_ref = :ref)"),
        {"t": ctx.tenant_id, "a": application_id, "ref": app["applicant_ref"]},
    ).scalars().all()
    conflicts = {(str(r), str(application_id)) for r in conflict_rows}
    pool = [Reviewer(str(r), s.reviewer_capacity - int(load.get(r, 0))) for r in reviewers]
    try:
        result = assign([str(application_id)], pool, conflicts, s.reviewers_per_application)
    except InfeasibleAssignment as exc:
        raise Conflict("No valid reviewer assignment exists.", blockers=exc.blockers) from exc
    chosen = result[str(application_id)]
    for rid in chosen:
        ctx.conn.execute(  # DB trigger re-checks conflicts (I1, last line of defence)
            text("INSERT INTO reviewer_assignments (tenant_id, actor, application_id, reviewer_id)"
                 " VALUES (:t, :a, :app, :r)"),
            {"t": ctx.tenant_id, "a": ctx.actor, "app": application_id, "r": uuid.UUID(rid)},
        )
    audit.write(ctx, "application.assign", "application", application_id, None, {"reviewers": len(chosen)})
    transition_application(ctx, application_id, "assigned")
    return [{"application_id": str(application_id), "reviewer_id": r} for r in chosen]


# ----- scoring -----


def submit_scores(ctx: Ctx, application_id: uuid.UUID, scores: dict[str, Any]) -> dict[str, Any]:
    app = get_application(ctx, application_id, lock=True)
    assignment = _assignment(ctx, application_id)
    if assignment is None:
        raise Forbidden("You are not assigned to this application.")
    # Service-level conflict check (I1); the DB trigger on reviews is the last line of defence.
    hit = ctx.conn.execute(
        text("SELECT 1 FROM conflicts WHERE tenant_id = :t AND reviewer_id = :r AND (application_id = :a"
             " OR applicant_ref = :ref) LIMIT 1"),
        {"t": ctx.tenant_id, "r": ctx.actor, "a": application_id, "ref": app["applicant_ref"]},
    ).first()
    if hit:
        raise ConflictOfInterest("You have a declared conflict with this applicant and cannot score it.")
    if app["status"] not in ("assigned", "under_review"):
        raise Conflict(f"Application is {app['status']}; scores cannot be submitted now.")
    existing = ctx.conn.execute(
        text("SELECT 1 FROM reviews WHERE application_id = :a AND reviewer_id = :r AND tenant_id = :t"),
        {"a": application_id, "r": ctx.actor, "t": ctx.tenant_id},
    ).first()
    if existing:
        raise Conflict("You have already submitted scores for this application.")
    sch = get_scholarship(ctx, app["scholarship_id"])
    try:
        parsed = validate_scores(sch["rubric"], scores)
    except ScoreError as exc:
        raise InvalidInput(str(exc)) from exc
    total = weighted_total(sch["rubric"], parsed)
    review_id, now, keys = uuid.uuid4(), datetime.now(UTC), get_keys()
    payload = build_payload(
        resource_type="review", resource_id=str(review_id), approved_version=1, decision="scored",
        reason=canonical_json(scores).decode(), rule_version=sch["rule_version"], signer_id=str(ctx.actor), timestamp=now,
    )
    signature, payload_hash = sign_payload(keys.signing_private, payload)
    ctx.conn.execute(
        text(
            "INSERT INTO reviews (id, tenant_id, actor, application_id, reviewer_id, scores, weighted_total, rule_version,"
            " signature, signed_payload_hash, signer_key_id, signed_at)"
            " VALUES (:id, :t, :a, :app, :a, CAST(:sc AS jsonb), :w, :rv, :sig, :h, :k, :at)"
        ),
        {"id": review_id, "t": ctx.tenant_id, "a": ctx.actor, "app": application_id, "sc": json.dumps(scores),
         "w": total, "rv": sch["rule_version"], "sig": signature, "h": payload_hash, "k": keys.signing_key_id, "at": now},
    )
    ctx.conn.execute(
        text("UPDATE reviewer_assignments SET status = 'completed', version = version + 1, actor = :a"
             " WHERE id = :i AND tenant_id = :t"),
        {"a": ctx.actor, "i": assignment["id"], "t": ctx.tenant_id},
    )
    audit.write(ctx, "review.submit", "review", review_id, None, {"hash": payload_hash})
    if app["status"] == "assigned":
        transition_application(ctx, application_id, "under_review")
    pending = ctx.conn.execute(
        text("SELECT count(*) FROM reviewer_assignments WHERE application_id = :a AND tenant_id = :t"
             " AND status <> 'completed'"),
        {"a": application_id, "t": ctx.tenant_id},
    ).scalar_one()
    if pending == 0:
        transition_application(ctx, application_id, "reviewed")
    return {"review_id": str(review_id), "weighted_total": str(total), "signed_payload_hash": payload_hash,
            "signer_key_id": keys.signing_key_id}


def score_comparison(ctx: Ctx, scholarship_id: uuid.UUID) -> list[dict[str, Any]]:
    sch = get_scholarship(ctx, scholarship_id)
    out = []
    apps = ctx.conn.execute(
        text("SELECT id, status FROM scholarship_applications WHERE tenant_id = :t AND scholarship_id = :s"
             " ORDER BY submitted_at, id"),
        {"t": ctx.tenant_id, "s": scholarship_id},
    ).mappings().all()
    for a in apps:
        reviews = ctx.conn.execute(
            text("SELECT reviewer_id, scores, weighted_total FROM reviews WHERE application_id = :a AND tenant_id = :t"
                 " ORDER BY reviewer_id"),
            {"a": a["id"], "t": ctx.tenant_id},
        ).mappings().all()
        if not reviews:
            continue
        items = [{"scores": r["scores"], "weighted_total": r["weighted_total"]} for r in reviews]
        d = disagreement(sch["rubric"], items)
        out.append({
            "application_id": str(a["id"]), "status": a["status"],
            "reviews": [{"reviewer_id": str(r["reviewer_id"]), "scores": r["scores"],
                         "weighted_total": str(r["weighted_total"])} for r in reviews],
            "mean_weighted_total": str((sum((Decimal(r["weighted_total"]) for r in reviews), Decimal(0))
                                        / len(reviews)).quantize(Decimal("0.0001"))),
            "spread": str(d.spread), "per_criterion_spread": {k: str(v) for k, v in d.per_criterion.items()},
            "disagreement_flag": d.flagged,
        })
    return out


# ----- snapshots -----


def create_snapshot(ctx: Ctx, scholarship_id: uuid.UUID) -> dict[str, Any]:
    sch = get_scholarship(ctx, scholarship_id)
    apps = ctx.conn.execute(
        text("SELECT id, version, requested_amount, submitted_at FROM scholarship_applications"
             " WHERE tenant_id = :t AND scholarship_id = :s AND status = 'reviewed' ORDER BY id"),
        {"t": ctx.tenant_id, "s": scholarship_id},
    ).mappings().all()
    if not apps:
        raise Conflict("There are no reviewed applications to snapshot.")
    entries = []
    for a in apps:
        reviews = ctx.conn.execute(
            text("SELECT id, reviewer_id, weighted_total, signed_payload_hash FROM reviews"
                 " WHERE application_id = :a AND tenant_id = :t ORDER BY reviewer_id"),
            {"a": a["id"], "t": ctx.tenant_id},
        ).mappings().all()
        mean = (sum((Decimal(r["weighted_total"]) for r in reviews), Decimal(0)) / len(reviews)).quantize(Decimal("0.0001"))
        entries.append({
            "application_id": str(a["id"]), "application_version": a["version"], "mean_score": str(mean),
            "requested_amount": str(a["requested_amount"]),
            "submitted_at": a["submitted_at"].astimezone(UTC).isoformat(),
            "reviews": [{"review_id": str(r["id"]), "reviewer_id": str(r["reviewer_id"]),
                         "weighted_total": str(r["weighted_total"]), "signed_payload_hash": r["signed_payload_hash"]}
                        for r in reviews],
        })
    payload = {"scholarship_id": str(scholarship_id), "rule_version": sch["rule_version"],
               "rubric_version": sch["rubric"].get("version"), "applications": entries}
    sid = ctx.conn.execute(
        text("INSERT INTO scores_snapshots (tenant_id, actor, scholarship_id, payload, payload_hash)"
             " VALUES (:t, :a, :s, CAST(:p AS jsonb), :h) RETURNING id"),
        {"t": ctx.tenant_id, "a": ctx.actor, "s": scholarship_id, "p": json.dumps(payload),
         "h": sha256_hex(canonical_json(payload))},
    ).scalar_one()
    audit.write(ctx, "snapshot.create", "scores_snapshot", sid, None, {"applications": len(entries)})
    return {"snapshot_id": str(sid), "applications": len(entries), "payload_hash": sha256_hex(canonical_json(payload))}


# ----- appeals, publishing -----


def open_appeal(ctx: Ctx, application_id: uuid.UUID, evidence: dict[str, Any], expected_version: int) -> dict[str, Any]:
    app = get_application(ctx, application_id)
    if app["applicant_user_id"] != ctx.actor:
        raise Forbidden("This is not your application.")
    if len(canonical_json(evidence)) > MAX_EVIDENCE_BYTES:
        raise InvalidInput("Appeal evidence is too large.")
    transition_application(ctx, application_id, "appealed", expected_version)
    appeal_id = uuid.uuid4()
    ctx.conn.execute(
        text("INSERT INTO appeals (id, tenant_id, actor, application_id, evidence_enc) VALUES (:i, :t, :a, :app, :e)"),
        {"i": appeal_id, "t": ctx.tenant_id, "a": ctx.actor, "app": application_id,
         "e": seal(ctx, "appeal_evidence", appeal_id, evidence)},
    )
    audit.write(ctx, "appeal.open", "appeal", appeal_id)
    return {"appeal_id": str(appeal_id), "status": "appealed"}


def list_appeals(ctx: Ctx) -> list[dict[str, Any]]:
    rows = ctx.conn.execute(
        text("SELECT * FROM appeals WHERE tenant_id = :t ORDER BY opened_at, id"), {"t": ctx.tenant_id}
    ).mappings().all()
    out = []
    for r in rows:
        app = get_application(ctx, r["application_id"])
        out.append({"id": str(r["id"]), "application_id": str(r["application_id"]), "status": r["status"],
                    "application_status": app["status"], "application_version": app["version"],
                    "evidence": unseal(ctx, "appeal_evidence", r["id"], r["evidence_enc"])})
    return out


def publish(ctx: Ctx, scholarship_id: uuid.UUID) -> dict[str, Any]:
    get_scholarship(ctx, scholarship_id)
    ids = ctx.conn.execute(
        text("SELECT id FROM scholarship_applications WHERE tenant_id = :t AND scholarship_id = :s"
             " AND status = 'approved' ORDER BY id"),
        {"t": ctx.tenant_id, "s": scholarship_id},
    ).scalars().all()
    if not ids:
        raise Conflict("There are no approved applications to publish.")
    for i in ids:
        transition_application(ctx, i, "published")
    return {"published": len(ids)}


def not_found_if_none(value: Any, what: str) -> Any:
    if value is None:
        raise NotFound(f"{what} not found.")
    return value
