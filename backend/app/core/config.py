from functools import lru_cache
from pathlib import Path

from pydantic import EmailStr, Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: str = Field(default="development", min_length=1)
    app_name: str = Field(default="Krikbuzz Live API", min_length=1)
    database_url: str = Field(min_length=1)
    database_execution_limit: int = Field(default=10, ge=1)
    database_execution_wait_seconds: float = Field(default=4, gt=0)
    database_pool_size: int = Field(default=5, ge=1, le=100)
    database_max_overflow: int = Field(default=10, ge=0, le=100)
    database_pool_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    database_pool_recycle_seconds: int = Field(default=1800, ge=60, le=86400)
    api_prefix: str = Field(default="/api", min_length=1)
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_algorithm: str = Field(default="HS256", min_length=1)
    access_token_expire_minutes: int = Field(default=15, gt=0)
    match_cycle_retention_per_fixture: int = Field(default=15, ge=1, le=15)
    admin_email: EmailStr
    allowed_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"])
    max_websocket_connections_per_user: int = Field(default=5, ge=1, le=100)
    chat_max_message_length: int = Field(default=500, ge=1, le=2000)
    moderation_provider: str = Field(default="none", min_length=1)
    moderation_model: str = ""
    moderation_base_url: str = ""
    moderation_api_key: SecretStr | None = None
    moderation_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    ai_provider: str = Field(default="none", min_length=1)
    ai_model: str = ""
    ai_api_key: SecretStr | None = None
    ai_base_url: str = ""
    ai_request_timeout_seconds: float = Field(default=8.0, gt=0, le=60)
    ask_ai_provider: str = Field(default="none", min_length=1)
    ask_ai_model: str = ""
    ask_ai_api_key: SecretStr | None = None
    ask_ai_base_url: str = ""
    ask_ai_request_timeout_seconds: float = Field(default=12.0, gt=0, le=60)
    ai_commentary_poll_seconds: float = Field(default=0.5, gt=0, le=30)
    ai_commentary_concurrency: int = Field(default=4, ge=1, le=32)
    ai_commentary_max_attempts: int = Field(default=4, ge=1, le=10)
    ai_commentary_lease_seconds: int = Field(default=60, ge=5, le=600)
    ai_commentary_min_partnership_runs: int = Field(default=50, ge=1, le=500)
    ai_commentary_required_rate_threshold: float = Field(default=10.0, gt=0, le=50)
    ai_ask_max_question_length: int = Field(default=500, ge=20, le=2000)
    ai_ask_rate_limit: int = Field(default=10, ge=1, le=100)
    ai_ask_rate_window_seconds: int = Field(default=60, ge=1, le=3600)

    @field_validator("api_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        normalized = value.rstrip("/")
        if not normalized.startswith("/"):
            raise ValueError("API_PREFIX must start with '/'")
        return normalized or "/"

    @field_validator("jwt_algorithm")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        allowed = {"HS256", "HS384", "HS512"}
        if value not in allowed:
            raise ValueError(f"JWT_ALGORITHM must be one of: {', '.join(sorted(allowed))}")
        return value

    @field_validator("admin_email")
    @classmethod
    def normalize_admin_email(cls, value: EmailStr) -> str:
        return str(value).lower()

    @field_validator("app_env")
    @classmethod
    def normalize_app_env(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("allowed_origins")
    @classmethod
    def validate_allowed_origins(cls, values: list[str]) -> list[str]:
        normalized = [value.rstrip("/") for value in values]
        if any(not value.startswith(("https://", "http://")) for value in normalized):
            raise ValueError("ALLOWED_ORIGINS entries must be absolute HTTP(S) origins")
        return normalized

    @model_validator(mode="after")
    def validate_production_configuration(self) -> "Settings":
        if self.app_env == "production":
            secret = self.jwt_secret_key.get_secret_value().casefold()
            if len(secret) < 32 or any(word in secret for word in ("replace", "change-me", "example", "development", "test-only")):
                raise ValueError("Production requires a private, random JWT_SECRET_KEY of at least 32 characters")
            if not self.allowed_origins:
                raise ValueError("Production requires ALLOWED_ORIGINS with the frontend origin")
            if any(not origin.startswith("https://") for origin in self.allowed_origins):
                raise ValueError("Production ALLOWED_ORIGINS must use HTTPS")
            if not self.database_url.startswith(("postgresql://", "postgresql+psycopg://")):
                raise ValueError("Production DATABASE_URL must select PostgreSQL")
            if self.ai_provider == "openai_compatible" and (
                not self.ai_api_key or not self.ai_api_key.get_secret_value() or not self.ai_model or not self.ai_base_url
            ):
                raise ValueError("AI_PROVIDER=openai_compatible requires AI_API_KEY, AI_MODEL and AI_BASE_URL")
            if self.ask_ai_provider.strip().lower() == "openai_compatible" and (
                not self.ask_ai_api_key
                or not self.ask_ai_api_key.get_secret_value()
                or not self.ask_ai_model
                or not self.ask_ai_base_url
            ):
                raise ValueError(
                    "ASK_AI_PROVIDER=openai_compatible requires ASK_AI_API_KEY, ASK_AI_MODEL and ASK_AI_BASE_URL"
                )
            if self.moderation_provider.strip().lower() == "openai_compatible" and (
                not self.moderation_api_key
                or not self.moderation_api_key.get_secret_value()
                or not self.moderation_model
                or not self.moderation_base_url
            ):
                raise ValueError(
                    "MODERATION_PROVIDER=openai_compatible requires MODERATION_API_KEY, "
                    "MODERATION_MODEL and MODERATION_BASE_URL"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        missing_fields = {
            str(error["loc"][0])
            for error in exc.errors()
            if error.get("type") == "missing" and error.get("loc")
        }
        if "database_url" in missing_fields:
            raise RuntimeError(
                "DATABASE_URL is required. Set it in "
                f"{BACKEND_ENV_FILE} or in the process environment."
            ) from exc
        if "jwt_secret_key" in missing_fields:
            raise RuntimeError(
                "JWT_SECRET_KEY is required. Set it in "
                f"{BACKEND_ENV_FILE} or in the process environment."
            ) from exc
        if "admin_email" in missing_fields:
            raise RuntimeError(
                "ADMIN_EMAIL is required. Set it in "
                f"{BACKEND_ENV_FILE} or in the process environment."
            ) from exc
        invalid_fields = ", ".join(sorted({str(error["loc"][0]) for error in exc.errors()}))
        raise RuntimeError(
            f"Backend configuration is invalid for: {invalid_fields}. "
            f"Check {BACKEND_ENV_FILE} and the process environment."
        ) from exc
