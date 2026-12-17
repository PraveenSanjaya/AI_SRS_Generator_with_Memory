"""Application configuration (12-factor, environment driven)."""
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"  # development | test | production
    database_url: str = "sqlite:///./dev.db"
    redis_url: str = "redis://localhost:6379/0"
    # inline = run jobs in the API process (dev/tests); celery = enqueue to Redis worker
    job_execution: str = "inline"

    # Auth
    auth_mode: str = "local"  # local | oidc
    jwt_secret: str = "dev-only-change-me-dev-only-change-me"
    session_ttl_minutes: int = 480
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    oidc_audience: str = ""
    frontend_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173"

    # AI
    ai_provider: str = "mock"  # mock | openai
    ai_api_key: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    ai_model: str = "gpt-4o-mini"
    ai_timeout_seconds: float = 60
    ai_max_retries: int = 2
    ai_daily_call_limit: int = 500
    embedding_provider: str = "mock"
    embedding_model: str = "mock-hash-64"
    embedding_dim: int = 64
    context_budget_chars: int = 12000
    recent_message_limit: int = 8
    prompt_version: str = "2026-10-v1"

    # Storage
    storage_backend: str = "local"  # local | azure
    storage_local_dir: str = "./storage"
    azure_storage_connection_string: str = ""
    azure_storage_container: str = "srs-files"
    max_upload_bytes: int = 5 * 1024 * 1024

    # GitHub
    github_token: str = ""
    github_api_url: str = "https://api.github.com"
    github_mode: str = "mock"  # mock | live

    applicationinsights_connection_string: str = ""
    log_level: str = "INFO"

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.is_production:
            if self.auth_mode == "local":
                raise ValueError("AUTH_MODE=local is not allowed when APP_ENV=production")
            if self.jwt_secret.startswith("dev-only"):
                raise ValueError("JWT_SECRET must be set to a strong secret in production")
            if "*" in self.cors_origin_list or not self.cors_origin_list:
                raise ValueError("CORS_ORIGINS must list explicit origins in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
