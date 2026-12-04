"""JSON API under /api/v1 (CLAUDE.md section 8)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile

from app.api.deps import ctx_for
from app.config import get_settings
from app.db import plain_conn, tenant_ctx
from app.errors import Forbidden, InvalidInput, NotFound
from app.schemas.requests import (
    AppealIn,
    ApplicationIn,
    ApproveIn,
    AwardPlanIn,
    ConfirmExtractionIn,
    ConflictIn,
    DecisionIn,
    EligibilityCheckIn,
    LoginIn,
    RegisterIn,
    ScholarshipIn,
    ScoresIn,
    UserIn,
)
from app.security import auth
from app.security.auth import Principal
from app.security.rbac import current_principal, require
from app.services import admin, applications, documents, eligibility_job, jobs, plans

router = APIRouter(prefix="/api/v1")

IdemKey = Header(default=None, alias="Idempotency-Key", min_length=1, max_length=128)

# ----- auth -----


@router.post("/auth/login")
def login(body: LoginIn, request: Request) -> dict[str, Any]:
    return auth.login(body.email, body.password, body.tenant_id, request.state.request_id)


@router.post("/auth/logout")
def logout(request: Request, p: Principal = Depends(current_principal)) -> dict[str, str]:
    with ctx_for(request, p) as ctx:
        auth.logout(ctx, p.token_id)
    return {"status": "logged_out"}


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, request: Request) -> dict[str, Any]:
    """Applicant self-signup only; the role is never client-supplied."""
    tenant = auth.default_tenant_id()
    with tenant_ctx(tenant, None, "applicant", request.state.request_id) as ctx:
        uid = auth.create_user(ctx, body.email, body.password, "applicant")
    return {"id": str(uid), "role": "applicant"}


@router.get("/auth/me")
def me(p: Principal = Depends(current_principal)) -> dict[str, str]:
    return {"user_id": str(p.user_id), "role": p.role, "tenant_id": str(p.tenant_id)}


# ----- users, conflicts (admin) -----


@router.post("/users", status_code=201)
def create_user(body: UserIn, request: Request, p: Principal = Depends(require("admin"))) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return admin.create_user(ctx, body.email, body.password, body.role)


@router.get("/users")
def list_users(request: Request, p: Principal = Depends(require("admin"))) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return admin.list_users(ctx)


@router.post("/conflicts", status_code=201)
def declare_conflict(
    body: ConflictIn, request: Request, p: Principal = Depends(require("admin", "committee", "reviewer"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return admin.declare_conflict(ctx, body.reviewer_id, body.application_id, body.applicant_ref, body.reason)


@router.get("/conflicts")
def list_conflicts(request: Request, p: Principal = Depends(require("admin", "committee"))) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return admin.list_conflicts(ctx)


# ----- scholarships -----


@router.post("/scholarships", status_code=201)
def create_scholarship(
    body: ScholarshipIn, request: Request, p: Principal = Depends(require("admin", "committee"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return admin.create_scholarship(ctx, body.model_dump(mode="python"))


@router.get("/scholarships")
def list_scholarships(
    request: Request, p: Principal = Depends(require("admin", "committee", "applicant"))
) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return admin.list_scholarships(ctx)


@router.get("/scholarships/{scholarship_id}")
def get_scholarship(
    scholarship_id: uuid.UUID, request: Request, p: Principal = Depends(require("admin", "committee"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return admin.get_scholarship_view(ctx, scholarship_id)


@router.get("/scholarships/{scholarship_id}/score-comparison")
def score_comparison(
    scholarship_id: uuid.UUID, request: Request, p: Principal = Depends(require("committee"))
) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return applications.score_comparison(ctx, scholarship_id)


@router.post("/scholarships/{scholarship_id}/scores-snapshots", status_code=201)
def create_snapshot(
    scholarship_id: uuid.UUID, request: Request, p: Principal = Depends(require("committee"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return applications.create_snapshot(ctx, scholarship_id)


@router.get("/scholarships/{scholarship_id}/award-plans")
def list_plans(
    scholarship_id: uuid.UUID, request: Request, p: Principal = Depends(require("committee"))
) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return plans.list_plans(ctx, scholarship_id)


@router.post("/scholarships/{scholarship_id}/publish")
def publish(scholarship_id: uuid.UUID, request: Request, p: Principal = Depends(require("committee"))) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return applications.publish(ctx, scholarship_id)


# ----- applications -----


@router.post("/applications", status_code=201)
def submit_application(
    body: ApplicationIn, request: Request, p: Principal = Depends(require("applicant"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return applications.submit(ctx, body.scholarship_id, body.evidence, body.requested_amount)


@router.get("/applications")
def list_applications(
    request: Request, scholarship_id: uuid.UUID | None = None, status: str | None = None,
    p: Principal = Depends(require("applicant", "reviewer", "committee")),
) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return applications.list_views(ctx, scholarship_id, status)


@router.get("/applications/{application_id}")
def get_application(
    application_id: uuid.UUID, request: Request, p: Principal = Depends(require("applicant", "reviewer", "committee"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return applications.get_view(ctx, application_id)


@router.post("/applications/{application_id}/assign-reviewers")
def assign_reviewers(
    application_id: uuid.UUID, request: Request, p: Principal = Depends(require("committee"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return {"assignments": applications.assign_reviewers(ctx, application_id)}


@router.post("/applications/{application_id}/scores", status_code=201)
def submit_scores(
    application_id: uuid.UUID, body: ScoresIn, request: Request, p: Principal = Depends(require("reviewer"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return applications.submit_scores(ctx, application_id, dict(body.scores))


@router.post("/applications/{application_id}/appeals", status_code=201)
def open_appeal(
    application_id: uuid.UUID, body: AppealIn, request: Request, p: Principal = Depends(require("applicant"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return applications.open_appeal(ctx, application_id, body.evidence, body.expected_version)


@router.get("/appeals")
def list_appeals(request: Request, p: Principal = Depends(require("committee"))) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return applications.list_appeals(ctx)


@router.post("/applications/{application_id}/documents", status_code=202)
async def upload_document(
    application_id: uuid.UUID, request: Request, doc_type: str = Form(max_length=40), file: UploadFile = File(...),
    p: Principal = Depends(require("applicant")),
) -> dict[str, Any]:
    """Multipart upload. Reads at most MAX_UPLOAD_BYTES + 1; never parses the file in this process."""
    limit = get_settings().max_upload_bytes
    data = await file.read(limit + 1)  # the client filename and content type are ignored
    with ctx_for(request, p) as ctx:
        return documents.upload(ctx, application_id, doc_type, data)


@router.get("/applications/{application_id}/documents")
def list_documents(
    application_id: uuid.UUID, request: Request, p: Principal = Depends(require("applicant", "committee"))
) -> list[dict[str, Any]]:
    with ctx_for(request, p) as ctx:
        return documents.list_documents(ctx, application_id)


@router.get("/documents/{document_id}/extraction")
def get_extraction(
    document_id: uuid.UUID, request: Request, p: Principal = Depends(require("applicant", "committee"))
) -> dict[str, Any]:
    """Advisory suggestions with confidence and source spans. Nothing here is used until a human confirms it."""
    with ctx_for(request, p) as ctx:
        return documents.get_extraction(ctx, document_id)


@router.post("/documents/{document_id}/extraction/confirm")
def confirm_extraction(
    document_id: uuid.UUID, body: ConfirmExtractionIn, request: Request,
    p: Principal = Depends(require("applicant", "committee")),
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return documents.confirm_extraction(ctx, document_id, body.values, body.expected_version)


@router.get("/documents/{document_id}/download")
def download_document(
    document_id: uuid.UUID, request: Request, p: Principal = Depends(require("applicant", "committee"))
) -> Response:
    with ctx_for(request, p) as ctx:
        data, _mime = documents.download(ctx, document_id)
    # fixed safe content type + attachment + nosniff, never the stored/declared type (section 11.1)
    return Response(data, media_type="application/octet-stream", headers={
        "Content-Disposition": 'attachment; filename="document.bin"', "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store"})


@router.get("/applications/{application_id}/suggestions")
def suggestions(
    application_id: uuid.UUID, request: Request, p: Principal = Depends(require("admin", "committee"))
) -> dict[str, Any]:
    """Advisory only (I8). Produced by the scikit-learn suggester job; never an input to any decision."""
    with ctx_for(request, p) as ctx:
        from sqlalchemy import text

        rows = ctx.conn.execute(
            text("SELECT category, priority, confidence, model_version, status FROM suggestions"
                 " WHERE application_id = :a AND tenant_id = :t ORDER BY created_at"),
            {"a": application_id, "t": ctx.tenant_id},
        ).mappings().all()
        return {"advisory": True, "suggestions": [
            {**dict(r), "confidence": None if r["confidence"] is None else str(r["confidence"])} for r in rows]}


# ----- blueprint operations (section 8.1) -----


@router.post("/p40/eligibility-checks", status_code=202)
def eligibility_checks(
    body: EligibilityCheckIn, request: Request, idempotency_key: str | None = IdemKey,
    p: Principal = Depends(require("committee")),
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return eligibility_job.request_check(ctx, body.application_id, body.rule_version, idempotency_key)


@router.post("/p40/award-plans", status_code=202)
def award_plans(
    body: AwardPlanIn, request: Request, idempotency_key: str | None = IdemKey,
    p: Principal = Depends(require("committee")),
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return plans.request_plan(ctx, body.scholarship_id, body.reviewed_scores_snapshot, idempotency_key)


@router.get("/jobs/{job_id}")
def get_job(job_id: uuid.UUID, request: Request, p: Principal = Depends(current_principal)) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return jobs.get_job_view(ctx, job_id)


@router.post("/reviews")
def decide(body: DecisionIn, request: Request, p: Principal = Depends(require("committee"))) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return plans.decide_application(ctx, body.resource_id, body.decision, body.reason, body.expected_version)


# ----- plans, exports, public -----


@router.get("/award-plans/{plan_id}")
def get_plan(plan_id: uuid.UUID, request: Request, p: Principal = Depends(require("committee"))) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return plans.get_plan_view(ctx, plan_id)


@router.post("/award-plans/{plan_id}/approve")
def approve_plan(
    plan_id: uuid.UUID, body: ApproveIn, request: Request, p: Principal = Depends(require("committee"))
) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return plans.approve_plan(ctx, plan_id, body.expected_version)


@router.get("/exports/{plan_id}")
def export(plan_id: uuid.UUID, request: Request, p: Principal = Depends(require("committee", "admin"))) -> dict[str, Any]:
    with ctx_for(request, p) as ctx:
        return plans.export_plan(ctx, plan_id)


@router.get("/public/scholarships/{scholarship_id}/awards")
def public_awards(scholarship_id: uuid.UUID, response: Response) -> dict[str, Any]:
    with plain_conn() as conn:
        awards = plans.public_awards(conn, scholarship_id)
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"awards": awards}


_ = (Forbidden, InvalidInput, NotFound)
