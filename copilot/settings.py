"""Configuration, read from environment variables only."""

from typing import Literal

from pydantic import Field, PositiveInt, SecretStr, field_validator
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
    chat_model: str = "chat-dev"
    # Stored on each run, so answers from different deployments can be told apart.
    profile: str = "local"
    judge: Literal["llm", "fake"] = "llm"
    judge_model: str = "judge"
    # Below this the answer goes to review. A guess until measured.
    confidence_threshold: float = Field(default=0.5, ge=0, le=1)
    # Caps what asking can spend, across all users.
    asks_per_hour: PositiveInt = 60
    # How long a run may wait for review before it expires.
    review_ttl_hours: PositiveInt = 72

    auth_secret: SecretStr | None = None
    admin_username: str | None = None
    admin_password: SecretStr | None = None

    @field_validator("auth_secret")
    @classmethod
    def _auth_secret_is_long_enough(cls, v: SecretStr | None) -> SecretStr | None:
        """Reject a short signing key, which makes session tokens guessable."""
        if v is not None and len(v.get_secret_value()) < 32:
            raise ValueError("AUTH_SECRET must be at least 32 characters")
        return v

    @property
    def cookie_secure(self) -> bool:
        """Whether session cookies need HTTPS; only local dev runs plain HTTP."""
        return self.env != "local"


def get_settings() -> Settings:
    """Return the settings as the environment holds them now."""
    return Settings()
