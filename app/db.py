"""Engine, transactions and tenant context (SET LOCAL app.tenant_id on every transaction, I6)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from app.config import get_settings
from app.errors import translate_db_error


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=10, max_overflow=10)


def reset_engine() -> None:
    """Used by tests after settings change."""
    if get_engine.cache_info().currsize:
        get_engine().dispose()
    get_engine.cache_clear()


@dataclass
class Ctx:
    """Everything a service needs: a tenant-scoped transaction plus who is acting."""

    conn: Connection
    tenant_id: uuid.UUID
    actor: uuid.UUID | None
    role: str
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)


@contextmanager
def tenant_ctx(
    tenant_id: uuid.UUID, actor: uuid.UUID | None, role: str, request_id: str | None = None, engine: Engine | None = None
) -> Iterator[Ctx]:
    """One transaction with the tenant set via SET LOCAL semantics (set_config(..., true))."""
    eng = engine or get_engine()
    try:
        with eng.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            yield Ctx(conn, tenant_id, actor, role, request_id or uuid.uuid4().hex)
    except DBAPIError as exc:
        mapped = translate_db_error(exc)
        if mapped is not None:
            raise mapped from exc
        raise


@contextmanager
def plain_conn(engine: Engine | None = None) -> Iterator[Connection]:
    """Pre-authentication access (SECURITY DEFINER functions only; no tenant table is readable)."""
    with (engine or get_engine()).begin() as conn:
        yield conn
