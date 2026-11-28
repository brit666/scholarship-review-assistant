import json
import sys
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
sys.path.insert(0, str(FIXTURES))


@pytest.fixture(scope="session")
def data() -> dict:
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (FIXTURES / "data").glob("*.json")}
