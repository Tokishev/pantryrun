"""Reads settings from environment variables (or a local .env file), so no secret or
deployment-specific value lives in the code."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./pantryrun.db"
    amplitude_api_key: str = ""
    session_secret: str = ""
    replay_sample_rate: float = 1.0


settings = Settings()
