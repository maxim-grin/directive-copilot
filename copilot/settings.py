"""Configuration, read from environment variables only."""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Everything that differs between environments."""

    # Optional here so the app can be imported and serve liveness without it.
    database_url: str | None = None
    env: str = "local"


def get_settings() -> Settings:
    """Return the settings as the environment holds them now."""
    return Settings()
