from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Literal
from decimal import Decimal
from pydantic import Field

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    AI_PROVIDER: Literal["anthropic", "gemini"] = "anthropic"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-sonnet-5-5"
    AI_MODE: Literal["live", "recorded", "cached", "fuzzy"] = "cached"
    AI_REPLAY_DIR: str = "./ai_recordings"
    AI_RECORD_SYNTHETIC: bool = False
    AI_MAPPING_VARIANT: Literal["S1", "S2", "S3", "S4"] = "S3"
    AI_MAPPING_CACHE_ENABLED: bool = False
    AI_MAPPING_CACHE_PATH: str = "./ai_mapping_cache/schema.sqlite3"
    AI_MAPPING_CACHE_TTL_SECONDS: int = Field(default=86400, ge=1)
    AI_MAPPING_CACHE_SHARED: bool = False
    LEXICAL_CONFIDENT_THRESHOLD: float = Field(default=0.85, ge=0.5, le=1.0)
    AI_ADJUDICATION_ENABLED: bool = False
    AI_REVIEW_ASSIST_ENABLED: bool = False
    AI_COLUMN_SUGGEST_ENABLED: bool = True
    AI_NOTE_DRAFT_ENABLED: bool = True
    AI_ADJUDICATION_LIMIT: int = Field(default=25, ge=0, le=100)
    AI_MAX_CALLS_PER_MIGRATION: int = Field(default=48, ge=1, le=300)
    AI_MAX_RESERVED_TOKENS: int = Field(default=320000, ge=1000)
    AI_MAX_ESTIMATED_USD: Decimal | None = Field(default=None, ge=0)
    AI_INPUT_USD_PER_MILLION: Decimal = Field(default=Decimal("0"), ge=0)
    AI_OUTPUT_USD_PER_MILLION: Decimal = Field(default=Decimal("0"), ge=0)
    GEMINI_ALLOW_NON_SYNTHETIC: bool = False
    DEMO_MODE: bool = False
    DEMO_DOCKER_GATEWAY: str = ""
    SESSION_SECRET_KEY: str = ""
    REPORT_SIGNING_KEY: str = ""
    EXPORT_ENCRYPTION_KEY: str = ""
    EXPORT_DIR: str = "./exports"
    TEMP_WORKSPACE_DIR: str = "./tmp_workspaces"
    FRONTEND_ORIGIN: str = "http://127.0.0.1:5173"
    VERCEL_FRONTEND_ORIGIN: str = ""

    MAX_AI_RETRIES: int = 2
    DEMO_CONTROLLER_PASSWORD: str = ""
    DEMO_SPECIALIST_PASSWORD: str = ""
    DEMO_ADMIN_PASSWORD: str = ""
    DEMO_VIEWER_PASSWORD: str = ""
    AUTH_USERS_FILE: str = ""
    SESSION_TTL_SECONDS: int = Field(default=1800, ge=60, le=14400)
    LOGIN_ATTEMPTS_PER_MINUTE: int = Field(default=10, ge=1, le=60)
    MAX_ACTIVE_WORKSPACES: int = Field(default=12, ge=1, le=64)
    MAX_WORKSPACES_PER_USER: int = Field(default=3, ge=1, le=64)
    WORKSPACE_IDLE_TTL_SECONDS: int = Field(default=7200, ge=300, le=86400)
    WORKSPACE_SWEEP_INTERVAL_SECONDS: int = Field(default=60, ge=1, le=3600)
    DUCKDB_MEMORY_LIMIT: str = "384MB"

    @property
    def frontend_origins(self) -> list[str]:
        return [origin for origin in (self.FRONTEND_ORIGIN, self.VERCEL_FRONTEND_ORIGIN) if origin]

    @property
    def secure_cookies(self):
        return self.APP_ENV not in {"development", "test"}

settings = Settings()


def configured_key(name: Literal["SESSION_SECRET_KEY", "REPORT_SIGNING_KEY"]) -> str:
    value = getattr(settings, name)
    retired_prefix = "demo_" + name.lower() + "_"
    if (not value.strip() or value.strip().startswith(retired_prefix)
            or (name == "SESSION_SECRET_KEY" and len(value) < 32)):
        raise ValueError(f"Set a private {name} in the environment.")
    return value
