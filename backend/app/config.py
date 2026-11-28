from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from typing import Literal

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    APP_ENV: str = "development"
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-sonnet-5-5"
    AI_MODE: Literal["live", "cached"] = "cached"
    DEMO_MODE: bool = True
    SESSION_SECRET_KEY: str = "demo_session_secret_key_change_in_production_32b!"
    REPORT_SIGNING_KEY: str = "demo_report_signing_key_secret_hmac256_change!"
    TEMP_WORKSPACE_DIR: str = "./tmp_workspaces"
    FRONTEND_ORIGIN: str = "http://localhost:5173"
    MAX_AI_RETRIES: int = 2
    DEMO_CONTROLLER_PASSWORD: str = "controller123"
    DEMO_SPECIALIST_PASSWORD: str = "specialist123"

settings = Settings()
