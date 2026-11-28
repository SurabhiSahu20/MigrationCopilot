from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
from typing import Literal
from secrets import token_urlsafe

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-sonnet-5-5"
    AI_MODE: Literal["live", "cached"] = "cached"
    DEMO_MODE: bool = True
    SESSION_SECRET_KEY: str = ""
    REPORT_SIGNING_KEY: str = ""
    EXPORT_DIR: str = "./exports"
    TEMP_WORKSPACE_DIR: str = "./tmp_workspaces"
    FRONTEND_ORIGIN: str = "http://localhost:5173"
    MAX_AI_RETRIES: int = 2
    DEMO_CONTROLLER_PASSWORD: str = "controller123"
    DEMO_SPECIALIST_PASSWORD: str = "specialist123"

    @field_validator("SESSION_SECRET_KEY")
    @classmethod
    def session_key(cls, value: str) -> str:
        if not value.strip() or value.startswith("demo_session_secret_key_"):
            return token_urlsafe(32)
        return value

settings = Settings()
