"""Environment-driven application configuration (no hardcoded secrets)."""

from __future__ import annotations

import base64
from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_DEFAULT_JWT = "local-dev-only-insecure-default-change-before-deploy"
_DEV_DEFAULT_SALT = "local-dev-hash-salt-change-before-deploy"


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "InsightEd"
    app_env: str = "development"
    app_debug: bool = False
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    jwt_secret_key: str = Field(default=_DEV_DEFAULT_JWT, min_length=16)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=15, ge=1, le=60)
    refresh_token_expire_days: int = Field(default=14, ge=1, le=90)
    cookie_secure: bool = False

    # AES-256-GCM encryption key (base64-encoded 32 bytes), kept separate from uploads & DB
    id_encryption_key: str = ""
    hash_salt: str = Field(default=_DEV_DEFAULT_SALT, min_length=16)
    ephemeral_upload_dir: str = "/var/insighted/ephemeral_uploads"

    # Auth lockout & rate limiting
    rate_limit_enabled: bool = True
    rate_limit_fail_closed: bool = False
    login_lockout_threshold: int = Field(default=5, ge=1, le=20)
    login_lockout_minutes: int = Field(default=15, ge=1, le=120)
    password_reset_expire_minutes: int = Field(default=30, ge=5, le=120)
    email_otp_expire_minutes: int = Field(default=10, ge=2, le=60)

    # Email provider abstraction (dev_outbox strictly forbidden outside dev/test)
    email_provider: str = "dev_outbox"
    dev_email_outbox_dir: str = "/tmp/insighted-dev-outbox"
    email_from: str = "no-reply@insighted.local"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True

    database_url: str = (
        "postgresql+asyncpg://insighted:insighted_local_dev_pw@postgres:5432/insighted"
    )

    redis_url: str = "redis://redis:6379/0"
    celery_broker_url: str = "redis://redis:6379/1"
    celery_result_backend: str = "redis://redis:6379/2"

    # LLM provider abstraction (Decision #8)
    llm_provider: str = "ollama"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    ollama_enabled: bool = False
    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_model: str = "llama3.2:3b"
    llm_timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)
    llm_max_retries: int = Field(default=1, ge=0, le=3)

    # Free & authorized external connectors only (Decision #9)
    digikey_client_id: str = ""
    digikey_client_secret: str = ""
    mouser_api_key: str = ""
    element14_api_key: str = ""
    open_library_user_agent: str = "InsightEd-Dev/0.1 (local-development@example.invalid)"

    # Open-World Discovery Engine (optional paid/external integrations disabled unless configured)
    open_world_discovery_enabled: bool = True
    open_world_browser_enabled: bool = False
    open_world_browser_max_concurrency: int = Field(default=2, ge=1, le=4)
    open_world_browser_timeout_seconds: float = Field(default=12.0, ge=3.0, le=30.0)
    open_world_max_page_bytes: int = Field(default=2_097_152, ge=65_536, le=5_242_880)
    open_world_llm_fallback_enabled: bool = False
    open_icecat_username: str = "openicecat-live"
    open_icecat_app_key: str = ""
    brave_search_api_key: str = ""
    searxng_base_url: str = ""
    discovery_bot_user_agent: str = "InsightEdBot/0.1 (+https://insighted.local/bot)"

    @field_validator("llm_provider")
    @classmethod
    def validate_llm_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"gemini", "ollama"}:
            raise ValueError("LLM_PROVIDER must be 'gemini' or 'ollama'")
        return normalized

    @field_validator("email_provider")
    @classmethod
    def validate_email_provider(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"dev_outbox", "smtp", "in_memory"}:
            raise ValueError("EMAIL_PROVIDER must be 'dev_outbox', 'smtp', or 'in_memory'")
        return normalized

    @model_validator(mode="after")
    def validate_production_security(self) -> Settings:
        env = self.app_env.strip().lower()
        is_dev_or_test = env in {"development", "test"}

        if self.id_encryption_key:
            try:
                normalized_key = self.id_encryption_key.strip().replace("-", "+").replace("_", "/")
                padding = "=" * ((4 - len(normalized_key) % 4) % 4)
                decoded = base64.b64decode(normalized_key + padding, validate=True)
            except Exception as exc:
                raise ValueError("ID_ENCRYPTION_KEY must be valid base64") from exc
            if len(decoded) != 32:
                raise ValueError("ID_ENCRYPTION_KEY must decode to exactly 32 bytes for AES-256-GCM")

        if not is_dev_or_test:
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true outside development/test environments")
            if self.email_provider == "dev_outbox":
                raise ValueError("EMAIL_PROVIDER='dev_outbox' is forbidden outside development/test")
            if (
                self.jwt_secret_key == _DEV_DEFAULT_JWT
                or self.jwt_secret_key.startswith("replace-with-")
                or len(self.jwt_secret_key) < 32
            ):
                raise ValueError(
                    "JWT_SECRET_KEY must be a strong random secret (>=32 chars) outside development/test"
                )
            if self.hash_salt == _DEV_DEFAULT_SALT or self.hash_salt.startswith("replace-with-"):
                raise ValueError("HASH_SALT must be customized outside development/test")
            if not self.id_encryption_key:
                raise ValueError("ID_ENCRYPTION_KEY is required outside development/test")
            if not self.rate_limit_enabled:
                raise ValueError(
                    "RATE_LIMIT_ENABLED must be true outside development/test environments"
                )
            if not self.rate_limit_fail_closed:
                raise ValueError(
                    "RATE_LIMIT_FAIL_CLOSED must be true outside development/test environments"
                )
        return self

    @property
    def is_dev_or_test(self) -> bool:
        return self.app_env.strip().lower() in {"development", "test"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached singleton settings instance."""
    return Settings()


settings = get_settings()
