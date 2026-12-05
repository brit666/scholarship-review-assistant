"""Container and deployment contract (CLAUDE.md 15.2, 20). Static checks run everywhere; the live check needs a stack.

Live: STACK_URL=https://localhost STACK_INSECURE=1 pytest tests/container  (the stack from `docker compose up -d`).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
LONG_RUNNING = ["caddy", "api", "worker-parse", "worker-ai", "beat", "db", "redis", "backup"]


def test_every_long_running_service_restarts_has_log_limits_and_no_new_privileges():
    for name in LONG_RUNNING:
        svc = SERVICES[name]
        assert svc["restart"] == "unless-stopped", name
        assert "no-new-privileges:true" in svc["security_opt"], name
        assert svc["logging"]["options"]["max-size"] and svc["logging"]["options"]["max-file"], name


def test_only_caddy_publishes_ports_and_only_80_and_443():
    published = {n: s["ports"] for n, s in SERVICES.items() if "ports" in s}
    assert list(published) == ["caddy"]
    assert sorted(published["caddy"]) == ["443:443", "80:80"]


def test_data_services_have_healthchecks_and_named_volumes_persist_certificates():
    for name in ("api", "db", "redis", "backup"):
        assert "healthcheck" in SERVICES[name], name
    for vol in ("pgdata", "objects", "secrets", "caddy_data", "backups"):
        assert vol in COMPOSE["volumes"]
    assert any(v.startswith("caddy_data:") for v in SERVICES["caddy"]["volumes"])  # no re-requesting certificates


def test_parse_worker_is_isolated_read_only_and_has_no_internet():
    w = SERVICES["worker-parse"]
    assert w["networks"] == ["internal"] and COMPOSE["networks"]["internal"]["internal"] is True
    assert w["read_only"] is True and "/tmp" in w["tmpfs"]
    assert str(w["mem_limit"]).lower() in {"1g", "1024m"}
    assert SERVICES["db"]["networks"] and "internal" in SERVICES["db"]["networks"]  # reachable without internet
    assert "internal" in SERVICES["redis"]["networks"]


def test_ocr_concurrency_is_one_and_memory_is_limited():
    assert "-c" in SERVICES["worker-parse"]["command"] and SERVICES["worker-parse"]["command"][-1] == "1"
    for name in ("api", "worker-parse", "worker-ai", "beat", "backup"):
        assert "mem_limit" in SERVICES[name], name


def test_init_runs_before_everything_that_touches_the_database():
    for name in ("api", "worker-parse", "worker-ai", "beat", "backup"):
        assert SERVICES[name]["depends_on"]["init"]["condition"] == "service_completed_successfully", name
    assert SERVICES["init"]["restart"] == "no"


def test_required_values_fail_with_a_message_naming_them():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "API_DOMAIN:?Set API_DOMAIN" in text and "FRONTEND_ORIGINS:?Set FRONTEND_ORIGINS" in text


def test_images_are_prebuilt_with_a_build_fallback_and_one_image_serves_all_roles():
    imgs = {SERVICES[n]["image"] for n in ("api", "worker-parse", "worker-ai", "beat", "init")}
    assert len(imgs) == 1 and next(iter(imgs)).startswith("ghcr.io/")
    assert SERVICES["api"]["build"] == "."


def test_dockerfile_is_multistage_non_root_pinned_and_ships_no_secrets():
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert df.count("FROM python:3.12-slim") == 2
    assert re.search(r"^USER appuser$", df, re.M) and "useradd" in df and "10001" in df
    for pkg in ("tesseract-ocr-ben", "tesseract-ocr-eng", "libmagic1"):
        assert pkg in df
    assert "requirements.lock" in df
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    assert ".env" in ignore and "secrets/" in ignore
    assert not re.search(r"^\s*(ENV|ARG)\s+\w*(KEY|PASSWORD|SECRET|TOKEN)", df, re.M | re.I)


def test_lockfile_pins_every_dependency():
    lines = [ln for ln in (ROOT / "requirements.lock").read_text().splitlines() if ln and not ln.startswith("#")]
    assert lines and all("==" in ln for ln in lines)
    names = {ln.split("==")[0].lower().replace("_", "-") for ln in lines}
    for dep in ("fastapi", "sqlalchemy", "celery", "ortools", "cryptography", "argon2-cffi", "google-genai"):
        assert dep in names


def test_caddy_terminates_https_for_api_domain_and_limits_the_body():
    c = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    assert "{$API_DOMAIN}" in c and "reverse_proxy api:8000" in c and "max_size" in c and "Strict-Transport-Security" in c
    assert "tls internal" not in c and "http://" not in c  # real certificates, never plain HTTP


def test_env_example_is_the_documented_structure_and_has_no_real_values():
    t = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key in ("GEMINI_API_KEY", "API_DOMAIN", "FRONTEND_ORIGINS", "ADMIN_EMAIL", "ADMIN_PASSWORD"):
        assert re.search(rf"^{key}=\s*(#.*)?$", t, re.M), key
    assert not re.search(r"AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z]{20,}", t)


def test_start_wrappers_check_what_the_readme_promises():
    sh = (ROOT / "start.sh").read_text(encoding="utf-8")
    bat = (ROOT / "start.bat").read_text(encoding="utf-8")
    for s in (sh, bat):
        for needle in ("docker info", ".env", "API_DOMAIN", "docker compose up -d --build", "API_BASE_URL"):
            assert needle in s, needle
        assert "80" in s and "443" in s
    code = [ln for ln in bat.lower().splitlines() if not ln.startswith("rem")]
    assert "powershell" not in " ".join(code), "start.bat must be plain cmd"


def test_workflows_exist_for_ci_images_and_pages():
    wf = ROOT / ".github" / "workflows"
    assert "ghcr.io" in (wf / "images.yml").read_text() and "github.sha" in (wf / "images.yml").read_text()
    assert "path: frontend" in (wf / "pages.yml").read_text()
    ci = (wf / "ci.yml").read_text()
    assert "ruff check" in ci and "mypy app/domain" in ci and "pytest" in ci


@pytest.mark.skipif(not os.environ.get("STACK_URL"), reason="set STACK_URL to test a running stack")
def test_live_stack_health_and_security_headers():
    import httpx

    base = os.environ["STACK_URL"].rstrip("/")
    verify = not os.environ.get("STACK_INSECURE")
    assert httpx.get(f"{base}/healthz", verify=verify).json() == {"status": "ok"}
    assert httpx.get(f"{base}/readyz", verify=verify).json() == {"status": "ok"}
    r = httpx.get(f"{base}/healthz", verify=verify, headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers  # not in FRONTEND_ORIGINS
    assert r.headers["x-frame-options"] == "DENY" and "max-age" in r.headers["strict-transport-security"]
    assert httpx.get(f"{base}/api/v1/auth/me", verify=verify).status_code == 401
