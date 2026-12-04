"""Reads settings from environment variables (or a local .env file), so no secret or
deployment-specific value lives in the code."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./pantryrun.db"
    amplitude_api_key: str = ""
    session_secret: str = ""
    replay_sample_rate: float = 1.0
    # Tagged on every tracked event as the `env` event property, so the hosted demo's
    # traffic can be filtered apart from local and simulated traffic in the same project.
    app_env: str = "local"
    # True behind HTTPS (the hosted demo): the session cookie is then sent over HTTPS only.
    https_only: bool = False


settings = Settings()
