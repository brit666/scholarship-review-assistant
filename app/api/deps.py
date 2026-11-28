"""Handler plumbing: every handler runs authenticate -> authorize role -> tenant context -> act -> audit."""

from __future__ import annotations

from contextlib import AbstractContextManager

from fastapi import Request

from app.db import Ctx, tenant_ctx
from app.security.auth import Principal


def ctx_for(request: Request, principal: Principal) -> AbstractContextManager[Ctx]:
    """One transaction with SET LOCAL app.tenant_id; commit on success, rollback on any error."""
    return tenant_ctx(principal.tenant_id, principal.user_id, principal.role, getattr(request.state, "request_id", None))
