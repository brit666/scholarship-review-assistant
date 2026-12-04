"""Durable jobs: a jobs row + an outbox row in ONE transaction; at-least-once dispatch; idempotent execution (section 10)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import text

from app import audit
from app.db import Ctx, plain_conn, tenant_ctx
from app.domain.state_machine import check_job_transition
from app.errors import Conflict, Forbidden, NotFound

MAX_ATTEMPTS = 5


class JobFailure(Exception):
    """A permanent, expected failure: the job ends `failed` with this error_code and its work is rolled back."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# Which Celery queue runs each kind: parse worker has no internet; the ai worker is the only one that calls a provider.
JOB_QUEUES = {"document_parse": "parse", "document_extract": "ai", "suggest": "ai"}


def create_job(
    ctx: Ctx, kind: str, input_ref: str, params: dict[str, Any], idempotency_key: str | None, auto_key: str
) -> dict[str, Any]:
    """Insert the job + outbox rows. Repeating the same Idempotency-Key returns the same job."""
    key = f"client:{idempotency_key}" if idempotency_key else f"auto:{auto_key}"
    row = ctx.conn.execute(
        text(
            "INSERT INTO jobs (tenant_id, actor, kind, input_ref, params, idempotency_key)"
            " VALUES (:t, :a, :k, :i, CAST(:p AS jsonb), :key) ON CONFLICT (tenant_id, idempotency_key) DO NOTHING"
            " RETURNING id"
        ),
        {"t": ctx.tenant_id, "a": ctx.actor, "k": kind, "i": input_ref, "p": json.dumps(params), "key": key},
    ).first()
    if row is None:
        existing = ctx.conn.execute(
            text("SELECT id, kind, input_ref, params, actor FROM jobs WHERE tenant_id = :t AND idempotency_key = :k"),
            {"t": ctx.tenant_id, "k": key},
        ).mappings().one()
        if existing["kind"] != kind or existing["input_ref"] != input_ref or existing["actor"] != ctx.actor:
            raise Conflict("This Idempotency-Key was already used for a different request.")
        return {"job_id": str(existing["id"]), "params": existing["params"], "created": False}
    job_id = row[0]
    ctx.conn.execute(
        text("INSERT INTO outbox (tenant_id, actor, job_id, payload) VALUES (:t, :a, :j, CAST(:p AS jsonb))"),
        {"t": ctx.tenant_id, "a": ctx.actor, "j": job_id,
         "p": json.dumps({"job_id": str(job_id), "tenant_id": str(ctx.tenant_id),
                         "queue": JOB_QUEUES.get(kind, "jobs")})},
    )
    audit.write(ctx, f"job.create.{kind}", "job", job_id)
    return {"job_id": str(job_id), "params": params, "created": True}


def get_job_view(ctx: Ctx, job_id: uuid.UUID) -> dict[str, Any]:
    row = ctx.conn.execute(
        text("SELECT * FROM jobs WHERE id = :i AND tenant_id = :t"), {"i": job_id, "t": ctx.tenant_id}
    ).mappings().first()
    if row is None:
        raise NotFound("Job not found.")
    if row["actor"] != ctx.actor:
        raise Forbidden("This job belongs to another user.")
    out: dict[str, Any] = {"state": row["state"], "progress": row["progress"], "output_refs": row["output_refs"]}
    if row["error_code"]:
        out["error_code"] = row["error_code"]
    return out


Handler = Callable[[Ctx, dict[str, Any]], dict[str, Any]]


def _handlers() -> dict[str, Handler]:
    from app.services import documents, eligibility_job, plans

    return {"eligibility_check": eligibility_job.run, "award_plan": plans.run_plan_job,
            "document_parse": documents.run_parse, "document_extract": documents.run_extract,
            "suggest": documents.run_suggest}


def run_job(tenant_id: uuid.UUID, job_id: uuid.UUID) -> str:
    """Execute a job. Safe to call any number of times: terminal jobs are no-ops and the work plus the
    `succeeded` mark commit atomically, so a crash/retry cannot apply an effect twice. Returns the final state."""
    # tx 1: claim the job and count the attempt (committed so the bound survives a crash)
    with tenant_ctx(tenant_id, None, "system") as ctx:
        job = ctx.conn.execute(
            text("SELECT * FROM jobs WHERE id = :i AND tenant_id = :t FOR UPDATE"), {"i": job_id, "t": tenant_id}
        ).mappings().first()
        if job is None:
            raise NotFound("Job not found.")
        if job["state"] in ("succeeded", "failed"):
            return str(job["state"])
        if job["attempts"] >= MAX_ATTEMPTS:
            check_job_transition("queued" if job["state"] == "queued" else "running", "failed")
            ctx.conn.execute(
                text("UPDATE jobs SET state = 'failed', error_code = 'MAX_ATTEMPTS', version = version + 1"
                     " WHERE id = :i AND tenant_id = :t"), {"i": job_id, "t": tenant_id})
            return "failed"
        if job["state"] == "queued":
            check_job_transition("queued", "running")
        ctx.conn.execute(
            text("UPDATE jobs SET state = 'running', attempts = attempts + 1, version = version + 1"
                 " WHERE id = :i AND tenant_id = :t"), {"i": job_id, "t": tenant_id})
        job = dict(job)
    handler = _handlers()[job["kind"]]
    # tx 2: the work and the terminal state commit together
    # An unexpected exception rolls tx 2 back entirely; Celery retries with backoff, bounded by MAX_ATTEMPTS.
    with tenant_ctx(tenant_id, job["actor"], "system") as ctx:
        locked = ctx.conn.execute(
            text("SELECT state FROM jobs WHERE id = :i AND tenant_id = :t FOR UPDATE"), {"i": job_id, "t": tenant_id}
        ).scalar_one()
        if locked in ("succeeded", "failed"):  # a concurrent replay already finished it
            return str(locked)
        sp = ctx.conn.begin_nested()
        try:
            refs = handler(ctx, job)
        except JobFailure as fail:
            sp.rollback()
            _finish(ctx, job_id, "failed", {}, fail.code)
            return "failed"
        sp.commit()
        _finish(ctx, job_id, "succeeded", refs, None)
        return "succeeded"


def mark_failed(tenant_id: uuid.UUID, job_id: uuid.UUID, code: str) -> None:
    """Called when Celery gives up: the job ends `failed` with an error_code instead of hanging in `running`."""
    with tenant_ctx(tenant_id, None, "system") as ctx:
        state = ctx.conn.execute(
            text("SELECT state FROM jobs WHERE id = :i AND tenant_id = :t FOR UPDATE"), {"i": job_id, "t": tenant_id}
        ).scalar_one()
        if state in ("queued", "running"):
            if state == "queued":
                check_job_transition("queued", "running")
                ctx.conn.execute(text("UPDATE jobs SET state = 'running' WHERE id = :i AND tenant_id = :t"),
                                 {"i": job_id, "t": tenant_id})
            _finish(ctx, job_id, "failed", {}, code)


def _finish(ctx: Ctx, job_id: uuid.UUID, state: str, refs: dict[str, Any], error_code: str | None) -> None:
    check_job_transition("running", state)
    ctx.conn.execute(
        text("UPDATE jobs SET state = :s, progress = :p, output_refs = CAST(:o AS jsonb), error_code = :e,"
             " version = version + 1 WHERE id = :i AND tenant_id = :t"),
        {"s": state, "p": 100 if state == "succeeded" else 0, "o": json.dumps(refs), "e": error_code,
         "i": job_id, "t": ctx.tenant_id},
    )
    audit.write(ctx, f"job.{state}", "job", job_id)


def dispatch_outbox(send: Callable[[dict[str, Any]], None], batch: int = 50) -> int:
    """Publish undispatched outbox rows, then mark them dispatched (at-least-once). Returns the number sent."""
    with plain_conn() as conn:
        rows = conn.execute(text("SELECT * FROM outbox_pending(:n)"), {"n": batch}).mappings().all()
    sent = 0
    for r in rows:
        send({"job_id": str(r["job_id"]), "tenant_id": str(r["tenant_id"]),
              "queue": (r["payload"] or {}).get("queue", "jobs")})
        with plain_conn() as conn:  # a crash between send and mark means a duplicate send, never a lost job
            conn.execute(text("SELECT outbox_mark_dispatched(:i)"), {"i": r["id"]})
        sent += 1
    return sent

