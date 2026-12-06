from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Literal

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
    AI_MAPPING_VARIANT: Literal["S1", "S2", "S3"] = "S3"
    AI_ADJUDICATION_ENABLED: bool = False
    AI_REVIEW_ASSIST_ENABLED: bool = False
    AI_ADJUDICATION_LIMIT: int = 25
    DEMO_MODE: bool = False
    SESSION_SECRET_KEY: str = ""
    REPORT_SIGNING_KEY: str = ""
    EXPORT_DIR: str = "./exports"
    TEMP_WORKSPACE_DIR: str = "./tmp_workspaces"
    FRONTEND_ORIGIN: str = "http://localhost:5173"
    MAX_AI_RETRIES: int = 2
    DEMO_CONTROLLER_PASSWORD: str = "controller123"
    DEMO_SPECIALIST_PASSWORD: str = "specialist123"

settings = Settings()


def configured_key(name: Literal["SESSION_SECRET_KEY", "REPORT_SIGNING_KEY"]) -> str:
    value = getattr(settings, name)
    retired_prefix = "demo_" + name.lower() + "_"
    if not value.strip() or value.strip().startswith(retired_prefix):
        raise ValueError(f"Set a private {name} in the environment.")
    return value
