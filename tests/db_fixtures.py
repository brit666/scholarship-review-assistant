"""Integration fixtures: a real Postgres (compose `db` or a CI service), migrated as the owner role.

The app under test connects as the non-owner `app` role, so RLS and privileges are exercised for real.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.security.auth import hash_password
from app.security.keys import ensure_keys, get_keys

OWNER_URL = os.environ.get("TEST_OWNER_URL", "postgresql+psycopg://owner@db:5432/postgres")
TEST_PASSWORD = "Test-Password-123"
_HASH = hash_password(TEST_PASSWORD)  # hashed once; argon2 is deliberately slow

TABLES = (
    "ai_cache, ai_usage, outbox, jobs, appeals, decisions, awards, award_plans, scores_snapshots, suggestions, extractions, documents,"
    " reviews, reviewer_assignments, conflicts, scholarship_applications, scholarships, auth_tokens, users, tenants,"
    " audit_events"
)


@pytest.fixture(scope="session")
def db_urls() -> Iterator[dict[str, str]]:
    name = f"test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(OWNER_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))
    base = make_url(OWNER_URL)
    owner = base.set(database=name).render_as_string(hide_password=False)
    app_url = base.set(database=name, username="app", password=None).render_as_string(hide_password=False)
    os.environ["ALEMBIC_URL"] = owner
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")
    os.environ["DATABASE_URL"] = app_url
    os.environ["OWNER_DATABASE_URL"] = owner
    ensure_keys(os.environ["SECRETS_DIR"])
    get_settings.cache_clear()
    get_keys.cache_clear()
    from app.db import reset_engine

    reset_engine()
    yield {"owner": owner, "app": app_url, "name": name}
    reset_engine()
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture(scope="session")
def owner_engine(db_urls):
    eng = create_engine(db_urls["owner"])
    yield eng
    eng.dispose()


@pytest.fixture(autouse=True)
def clean_db(db_urls, owner_engine):
    with owner_engine.begin() as c:
        c.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    yield


class World:
    """Direct-SQL builder (as the owner) for users/tenants; everything else goes through the API."""

    def __init__(self, engine) -> None:
        self.engine = engine
        self.tenant_id = self.make_tenant("Test Foundation")
        self.users: dict[str, dict] = {}

    def make_tenant(self, name: str) -> uuid.UUID:
        with self.engine.begin() as c:
            return c.execute(text("INSERT INTO tenants (name) VALUES (:n) RETURNING id"), {"n": name}).scalar_one()

    def make_user(self, email: str, role: str, tenant_id: uuid.UUID | None = None) -> uuid.UUID:
        with self.engine.begin() as c:
            return c.execute(
                text("INSERT INTO users (tenant_id, email, password_hash, role) VALUES (:t, :e, :p, :r) RETURNING id"),
                {"t": tenant_id or self.tenant_id, "e": email, "p": _HASH, "r": role},
            ).scalar_one()


@pytest.fixture
def world(owner_engine) -> World:
    return World(owner_engine)


@pytest.fixture
def client(db_urls):
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app())
