from app.config import Settings
from app.init import preflight


def s(**kw):
    base = dict(api_domain="api.example.test", frontend_origins="https://x.github.io", admin_email="a@example.test",
                admin_password="a-long-enough-password", gemini_api_key="test-key", _env_file=None)
    base.update(kw)
    return Settings(**base)


def test_complete_config_has_no_problems():
    assert preflight(s(), admin_exists=False) == []


def test_each_missing_required_value_is_named():
    assert any("API_DOMAIN" in p for p in preflight(s(api_domain=""), True))
    assert any("FRONTEND_ORIGINS" in p for p in preflight(s(frontend_origins=""), True))
    assert any("ADMIN_EMAIL" in p for p in preflight(s(admin_email=""), False))
    assert any("ADMIN_PASSWORD" in p for p in preflight(s(admin_password="short"), False))


def test_admin_credentials_only_required_while_no_admin_exists():
    assert preflight(s(admin_email="", admin_password=""), admin_exists=True) == []


def test_wildcard_origin_is_refused():
    assert any("exact" in p for p in preflight(s(frontend_origins="*"), True))


def test_selected_provider_key_is_named():
    assert any("GEMINI_API_KEY" in p for p in preflight(s(gemini_api_key=""), True))
    assert preflight(s(ai_provider="openrouter", gemini_api_key="", openrouter_api_key="k", openrouter_model="m/x"), True) == []
    probs = preflight(s(ai_provider="openrouter", gemini_api_key=""), True)
    assert any("OPENROUTER_API_KEY" in p for p in probs) and any("OPENROUTER_MODEL" in p for p in probs)
    assert any("AI_PROVIDER" in p for p in preflight(s(ai_provider="fake"), True))
