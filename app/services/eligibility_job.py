"""Eligibility check job: submitted -> validated -> eligible | ineligible, decided only by the pure rule function (I9)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text

from app import audit
from app.db import Ctx
from app.domain.eligibility import evaluate
from app.errors import Conflict, InvalidInput
from app.services import documents
from app.services.common import get_application, get_scholarship, transition_application, unseal
from app.services.jobs import JobFailure, create_job


def request_check(ctx: Ctx, application_id: uuid.UUID, rule_version: str, idempotency_key: str | None) -> dict[str, Any]:
    app = get_application(ctx, application_id)
    sch = get_scholarship(ctx, app["scholarship_id"])
    if sch["rule_version"] != rule_version:
        raise Conflict("rule_version does not match the scholarship's approved rule version.",
                       expected_rule_version=sch["rule_version"])
    job = create_job(
        ctx, "eligibility_check", str(application_id), {"rule_version": rule_version}, idempotency_key,
        auto_key=f"eligibility_check:{application_id}:{rule_version}",
    )
    return {"check_id": job["job_id"], "job_id": job["job_id"]}


def run(ctx: Ctx, job: dict[str, Any]) -> dict[str, Any]:
    application_id = uuid.UUID(job["input_ref"])
    rule_version = job["params"]["rule_version"]
    app = get_application(ctx, application_id, lock=True)
    sch = get_scholarship(ctx, app["scholarship_id"])
    if sch["rule_version"] != rule_version:
        raise JobFailure("RULE_VERSION_CHANGED")
    if app["status"] != "submitted":
        # replay / already processed: report the stored result, change nothing
        return {"application_id": str(application_id), "status": app["status"]}
    evidence = unseal(ctx, "application_evidence", app["id"], app["evidence_enc"])
    if documents.pending_documents(ctx, application_id):
        raise JobFailure("DOCUMENTS_NOT_READY")  # uploaded files are still being scanned/parsed
    # manual evidence + CONFIRMED document fields only; suggested values never count (I8, I9)
    declared = isinstance(evidence.get("documents"), list)
    evidence = documents.confirmed_evidence(ctx, application_id, evidence)
    if not declared and not evidence["documents"]:
        raise JobFailure("VALIDATION_FAILED")  # neither declared documents nor accepted uploads
    transition_application(ctx, application_id, "validated")
    result = evaluate(evidence, {**sch["rules"], "rule_version": sch["rule_version"]})
    target = "eligible" if result.passed else "ineligible"
    transition_application(
        ctx, application_id, target,
        extra_sets=", eligibility_result = CAST(:res AS jsonb)", extra_params={"res": json.dumps(result.to_json())},
    )
    audit.write(ctx, "eligibility.evaluated", "application", application_id, None,
                {"passed": result.passed, "rule_version": rule_version})
    return {"application_id": str(application_id), "status": target}


_ = (text, InvalidInput)
