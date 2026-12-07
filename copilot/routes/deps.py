"""Request dependencies: the stores, the pipeline, the user and role checks."""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, ConfigDict

from copilot.auth import read_token
from copilot.graph import Pipeline
from copilot.llm import get_chat_model, get_embedder, get_judge
from copilot.runs import RunStore, SqlRunStore
from copilot.search import Passage, hybrid
from copilot.settings import Settings, get_settings
from copilot.usage import load_prices
from copilot.users import Role, SqlUserStore, User, UserStore

logger = logging.getLogger(__name__)

COOKIE = "session"


class Empty(BaseModel):
    """Body of a state-changing route with no fields.

    Requiring JSON keeps a plain HTML form POST from reaching the route.
    """

    model_config = ConfigDict(extra="forbid")


def request_settings(request: Request) -> Settings:
    """Return the settings the app was built with, else the environment's now."""
    return request.app.state.settings or get_settings()


def auth_secret(settings: Settings) -> str:
    """Return the signing key; raise 503 when the deployment has none."""
    if settings.auth_secret is None:
        raise HTTPException(status_code=503, detail="Login is not configured")
    return settings.auth_secret.get_secret_value()


def get_store(request: Request) -> UserStore:
    """Return the injected store, else one on the database; 503 without a URL."""
    if request.app.state.users is not None:
        store: UserStore = request.app.state.users
        return store
    url = request_settings(request).database_url
    if not url:
        raise HTTPException(status_code=503, detail="Database not configured")
    return SqlUserStore(url)


Store = Annotated[UserStore, Depends(get_store)]


def get_runs(request: Request) -> RunStore:
    """Return the injected run store, else one on the database; 503 without a URL."""
    if request.app.state.runs is not None:
        store: RunStore = request.app.state.runs
        return store
    url = request_settings(request).database_url
    if not url:
        raise HTTPException(status_code=503, detail="Database not configured")
    return SqlRunStore(url)


Runs = Annotated[RunStore, Depends(get_runs)]


def get_pipeline(request: Request) -> Pipeline:
    """Return the injected pipeline, else one built on first use and then kept.

    Raises 503, logging which variable, while a setting it needs is missing.
    """
    if request.app.state.pipeline is None:
        settings = request_settings(request)
        try:
            # Two first asks at once may each build one; either serves.
            request.app.state.pipeline = _build_pipeline(
                settings, request.app.state.runs
            )
        except ValueError as exc:
            logger.error("asking is not configured: %s", exc)
            raise HTTPException(
                status_code=503, detail="Asking is not configured"
            ) from None
    pipeline: Pipeline = request.app.state.pipeline
    return pipeline


def _build_pipeline(settings: Settings, runs: RunStore | None) -> Pipeline:
    """Build the pipeline ``settings`` describe; ``ValueError`` names a missing one.

    ``runs`` of ``None`` means runs go to the database.
    """
    url, model_name = settings.database_url, settings.embed_model_name
    if not url:
        raise ValueError("DATABASE_URL is not set")
    if not model_name:
        raise ValueError("EMBED_MODEL_NAME is not set")
    embedder = get_embedder(settings)

    def retrieve(question: str) -> list[Passage]:
        """Return the passages closest to ``question``."""
        [vector] = embedder.embed([settings.embed_query_prefix + question])
        return hybrid(url, question, vector, model_name)

    prices = load_prices()
    return Pipeline(
        SqlRunStore(url) if runs is None else runs,
        retrieve,
        get_chat_model(settings),
        prices,
        settings.profile,
        settings.asks_per_hour,
        get_judge(settings, prices),
        settings.confidence_threshold,
        # Replaced by the Postgres saver once the review API lands.
        InMemorySaver(),
    )


def current_user(request: Request, store: Store) -> User:
    """Return the enabled user the session cookie names; 401 otherwise.

    The user is loaded on every request, so a disable or role change applies
    to cookies already issued.
    """
    secret = auth_secret(request_settings(request))
    user_id = read_token(request.cookies.get(COOKIE, ""), secret)
    user = store.by_id(user_id) if user_id is not None else None
    if user is None or user.disabled:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def require_role(*roles: Role) -> Callable[..., User]:
    """Return a dependency that admits only users holding one of ``roles``."""

    def check(user: Annotated[User, Depends(current_user)]) -> User:
        """Return the user, or raise 403 if their role is not allowed."""
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Forbidden")
        return user

    return check
