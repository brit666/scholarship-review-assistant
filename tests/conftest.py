import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
sys.path.insert(0, str(FIXTURES))

# Environment must be in place before any app module reads settings.
_SECRETS = tempfile.mkdtemp(prefix="sra-secrets-")
os.environ.setdefault("SECRETS_DIR", _SECRETS)
os.environ.setdefault("OBJECT_STORE_DIR", tempfile.mkdtemp(prefix="sra-objects-"))
os.environ.setdefault("ALLOW_FAKE_AI", "1")
os.environ.setdefault("FRONTEND_ORIGINS", "http://localhost:8080")
os.environ.setdefault("API_DOMAIN", "localhost")
os.environ.setdefault("LOGIN_MAX_FAILURES", "5")
OWNER_URL = os.environ.get("TEST_OWNER_URL", "postgresql+psycopg://owner@db:5432/postgres")


@pytest.fixture(scope="session")
def data() -> dict:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (FIXTURES / "data").glob("*.json")}
