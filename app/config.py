"""Settings. Defaults for every advanced setting live here (CLAUDE.md section 5)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # required (enforced by the preflight, added in Phase 2/3)
    gemini_api_key: str = ""
    api_domain: str = ""
    frontend_origins: str = ""
    admin_email: str = ""
    admin_password: str = ""

    # optional
    ai_provider: str = "gemini"
    gemini_model: str = ""
    openrouter_api_key: str = ""
    openrouter_model: str = ""
    ollama_url: str = "http://host.docker.internal:11434"
    ollama_model: str = "qwen2.5:3b"
    object_store_dir: str = "/var/lib/objects"
    suggester_model_path: str = "/srv/models/suggester-tfidf-lr-v1.joblib"

    # advanced
    ocr_enabled: bool = True
    ai_confidence_threshold: float = 0.70
    ai_timeout_seconds: int = 30
    ai_max_input_chars: int = 12000
    ai_max_output_tokens: int = 800
    ai_daily_request_budget: int = 200
    token_ttl_minutes: int = 60
    max_upload_bytes: int = 5_242_880
    max_pdf_pages: int = 20
    max_image_pixels: int = 25_000_000
    allowed_hosts: str = "*"

    # workflow defaults (advanced; defaults live here, nobody edits them)
    reviewers_per_application: int = 2
    reviewer_capacity: int = 10
    login_max_failures: int = 5
    login_lock_seconds: int = 900
    default_tenant_name: str = "Default Foundation"
    secrets_dir: str = "/run/secrets-app"

    # internal service addresses: containers reach each other by compose service name
    database_url: str = "postgresql+psycopg://app@db:5432/app"
    owner_database_url: str = "postgresql+psycopg://owner@db:5432/app"
    redis_url: str = "redis://redis:6379/0"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.frontend_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
