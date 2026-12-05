"""Request dependencies: the user store, the logged-in user and role checks."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from copilot.auth import read_token
from copilot.settings import Settings, get_settings
from copilot.users import Role, SqlUserStore, User, UserStore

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
