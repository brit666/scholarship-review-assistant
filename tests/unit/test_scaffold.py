import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).parents[2]


def test_health_endpoints():
    c = TestClient(create_app())
    assert c.get("/healthz").json() == {"status": "ok"}
    assert c.get("/readyz").status_code == 200


def test_config_defaults_match_claude_md():
    s = Settings(_env_file=None)
    assert s.ai_provider == "gemini"
    assert s.ai_confidence_threshold == 0.70
    assert s.max_upload_bytes == 5_242_880
    assert s.max_pdf_pages == 20
    assert s.max_image_pixels == 25_000_000
    assert s.token_ttl_minutes == 60
    assert s.ai_daily_request_budget == 200


def test_cors_origins_parsing():
    s = Settings(_env_file=None, frontend_origins="https://a.example, https://b.example")
    assert s.cors_origins == ["https://a.example", "https://b.example"]


def test_env_example_structure():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key in ("GEMINI_API_KEY", "API_DOMAIN", "FRONTEND_ORIGINS", "ADMIN_EMAIL", "ADMIN_PASSWORD"):
        # required keys exist and carry no value
        assert re.search(rf"^{key}=\s+#", text, re.M), key
    assert "AI_PROVIDER=gemini" in text
    for header in ("REQUIRED", "OPTIONAL", "ADVANCED", "DEVELOPER ONLY"):
        assert f"===== {header}" in text


def test_gitignore_covers_secrets():
    lines = (ROOT / ".gitignore").read_text().split()
    for entry in (".env", "secrets/", "var/"):
        assert entry in lines


def test_frontend_has_no_hardcoded_host_outside_config():
    pattern = re.compile(r"localhost|http://")
    for path in (ROOT / "frontend").rglob("*"):
        if not path.is_file() or path.name == "config.js":
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if pattern.search(line):
                assert "Content-Security-Policy" in line, f"{path}: {line}"


def test_frontend_pages_use_relative_links_and_csp():
    for page in (ROOT / "frontend").glob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert "Content-Security-Policy" in html
        assert 'src="/' not in html and 'href="/' not in html
