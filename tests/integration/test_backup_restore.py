"""Backup -> restore into a fresh database -> invariants and signatures still verify (CLAUDE.md 15.2).

Uses the real pg_dump/pg_restore, the same custom-format dump that deploy/backup.sh writes. Skipped when the
tools are missing or their major version differs from the server's (the compose `backup` image always matches).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.security.keys import get_keys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))


def _tool_major(tool: str) -> int | None:
    exe = shutil.which(tool)
    if not exe:
        return None
    out = subprocess.run([exe, "--version"], capture_output=True, text=True, check=True).stdout
    m = re.search(r"\(PostgreSQL\)\s+(\d+)", out)
    return int(m.group(1)) if m else None


@pytest.fixture
def pg_tools(owner_engine):
    with owner_engine.connect() as c:
        server = int(c.execute(text("SHOW server_version_num")).scalar_one()) // 10000
    if _tool_major("pg_dump") != server or _tool_major("pg_restore") != server:
        pytest.skip(f"pg_dump/pg_restore for PostgreSQL {server} not available")


def _cli_args(url: str) -> list[str]:
    u = make_url(url)
    args = ["-h", u.host or "localhost", "-p", str(u.port or 5432), "-U", u.username or "owner"]
    return args


def _restore_into_fresh_db(db_urls, tmp_path):
    owner_url = make_url(db_urls["owner"])
    dump = tmp_path / "db.dump"
    env = {**os.environ, **({"PGPASSWORD": owner_url.password} if owner_url.password else {})}
    subprocess.run(["pg_dump", "--format=custom", "--no-owner", *_cli_args(db_urls["owner"]),
                    "-d", owner_url.database, "-f", str(dump)], check=True, env=env)
    fresh = f"restore_{uuid.uuid4().hex[:10]}"
    admin = create_engine(owner_url.set(database="postgres").render_as_string(hide_password=False),
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{fresh}"'))
    subprocess.run(["pg_restore", "--no-owner", "--exit-on-error", *_cli_args(db_urls["owner"]), "-d", fresh, str(dump)],
                   check=True, env=env)
    return fresh, admin, owner_url.set(database=fresh).render_as_string(hide_password=False)


def test_restored_database_passes_every_invariant_and_signature_check(client, world, db_urls, tmp_path, pg_tools):
    from scripts.verify_restore import run_checks
    from tests.integration.test_invariants import _approved

    _approved(client, world)
    assert run_checks(db_urls["owner"]) == []  # sanity: the source is healthy

    fresh, admin, url = _restore_into_fresh_db(db_urls, tmp_path)
    try:
        assert run_checks(url) == []
        eng = create_engine(url)
        with eng.connect() as c:
            assert c.execute(text("SELECT count(*) FROM decisions")).scalar_one() == 2
            # RLS and the immutability trigger survived the round trip (I4, I6)
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'awards'")).scalar_one()
            with pytest.raises(Exception, match=r"(?i)immutable|approved|append|cannot"):
                c.execute(text("DELETE FROM decisions"))
        eng.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{fresh}" WITH (FORCE)'))
        admin.dispose()


def test_restore_check_fails_when_a_signed_row_was_altered_before_backup(client, world, db_urls, owner_engine, tmp_path, pg_tools):
    from scripts.verify_restore import run_checks
    from tests.integration.test_invariants import _approved

    _approved(client, world)
    with owner_engine.begin() as c:
        c.execute(text("ALTER TABLE decisions DISABLE TRIGGER immutable"))
        c.execute(text("UPDATE decisions SET reason = 'edited after signing' WHERE id = (SELECT id FROM decisions LIMIT 1)"))
        c.execute(text("ALTER TABLE decisions ENABLE TRIGGER immutable"))
    fresh, admin, url = _restore_into_fresh_db(db_urls, tmp_path)
    try:
        failures = run_checks(url)
        assert any("decision signature" in f for f in failures)
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{fresh}" WITH (FORCE)'))
        admin.dispose()


def test_verify_detects_a_wrong_signing_key(client, world, db_urls, tmp_path, monkeypatch):
    """A restore with the wrong keys (database restored, secrets volume not) must fail loudly, not silently."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from scripts import verify_restore
    from tests.integration.test_invariants import _approved

    _approved(client, world)
    real = get_keys()
    other = type(real)(real.data_key, real.signing_private, Ed25519PrivateKey.generate().public_key(), "other")
    monkeypatch.setattr(verify_restore, "get_keys", lambda: other)
    monkeypatch.setattr("app.services.signing.get_keys", lambda: other)
    assert any("do not verify" in f for f in verify_restore.run_checks(db_urls["owner"]))
    assert get_settings().secrets_dir  # keys are loaded from the secrets dir, never the database
