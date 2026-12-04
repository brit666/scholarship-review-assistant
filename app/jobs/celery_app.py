"""Celery app. The Postgres jobs/outbox tables are the source of truth; Redis is only the delivery channel."""

from __future__ import annotations

import uuid
from typing import Any

from celery import Celery

from app.config import get_settings

settings = get_settings()
celery = Celery("app", broker=settings.redis_url, backend=None)
celery.conf.update(
    task_acks_late=True,  # a worker crash redelivers the task; run_job is idempotent
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_default_queue="jobs",
    broker_connection_retry_on_startup=True,
    beat_schedule={"dispatch-outbox": {"task": "app.jobs.celery_app.dispatch_outbox", "schedule": 5.0}},
)


@celery.task(
    name="app.jobs.celery_app.run_job", bind=True, acks_late=True, max_retries=5, retry_backoff=True, retry_jitter=True
)
def run_job_task(self: Any, tenant_id: str, job_id: str) -> str:
    from app.services.jobs import mark_failed, run_job

    try:
        return run_job(uuid.UUID(tenant_id), uuid.UUID(job_id))
    except Exception as exc:
        if self.request.retries >= self.max_retries:
            mark_failed(uuid.UUID(tenant_id), uuid.UUID(job_id), "INTERNAL_ERROR")
            return "failed"
        raise self.retry(exc=exc) from exc


@celery.task(name="app.jobs.celery_app.dispatch_outbox")
def dispatch_outbox_task() -> int:
    from app.services.jobs import dispatch_outbox

    return dispatch_outbox(lambda p: run_job_task.apply_async(args=[p["tenant_id"], p["job_id"]], queue=p.get("queue", "jobs")))
