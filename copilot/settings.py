"""Configuration, read from environment variables only."""

from typing import Literal

from pydantic import PositiveInt, SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Everything that differs between environments."""

    # Optional here so the app can be imported and serve liveness without it.
    database_url: str | None = None
    env: str = "local"

    llm_provider: Literal["openai_compatible", "fake"] = "openai_compatible"
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = None
    embed_model: str = "embed"
    # What the embedding model is called behind the alias; stored on each chunk.
    embed_model_name: str | None = None
    # Fixes the chunks.embedding column width; changing it needs a new table.
    embed_dim: PositiveInt = 768
    # Trailing spaces matter: "search_document:" without one changes the embedding.
    embed_doc_prefix: str = ""
    embed_query_prefix: str = ""


def get_settings() -> Settings:
    """Return the settings as the environment holds them now."""
    return Settings()
